"""Reviewed monthly gross stack emissions, by published plant and unit."""

import csv
from functools import lru_cache
from hashlib import sha256
from io import StringIO

from .paths import REPOSITORY


PATH = REPOSITORY / 'data/power_stack_history/2026-11-22/kospo-unit-month.csv'
DIGEST = '1bc9220fc1a61f6a5c8ab8e73c4c049b812f5a697392bae9e25013ba826492e8'
SOURCE = {
    'title': '한국남부발전 대기오염물질 배출량 현황 · 2025년 12월판',
    'url': 'https://www.data.go.kr/data/15099713/fileData.do',
    'locator': '사업장명·호기·년월별 총먼지, 질소산화물, 황산화물(kg)',
    'raw_sha256': '8f43fa3b2144d39bb022030d0b768733ea8901275ed9558aa9834c0de854ef8d',
}
FACILITIES = {
    'light': ('삼척빛드림본부', '삼척시', ('1A','1B','2A','2B'), 2018),
    'hadong': ('하동빛드림본부', '하동군', tuple(map(str,range(1,9))), 2010),
    'namjeju': ('남제주빛드림본부(기력)', '서귀포시', ('1','2'), 2010),
}
POLLUTANTS = {'dust':'총먼지','nox':'NOx','sox':'SOx'}
LAST_YEAR = 2025

# 사업보고서 II.3.라.(1)의 실제 생산실적 표. 인접한 생산능력·가동률 표와 분리한다.
PRODUCTION_SOURCES = (
    {'title':'한국남부발전 2025년 사업보고서 · 발전소별 생산실적',
     'url':'https://dart.fss.or.kr/report/viewer.do?rcpNo=20260330000716&dcmNo=11194707&eleId=12&offset=121240&length=70418&dtd=dart4.xsd',
     'raw_sha256':'ef86c7fc9d561333a59fcae631af3a86701932f74ca65b8639582dfa53df4f5c'},
    {'title':'한국남부발전 2024년 사업보고서 · 발전소별 생산실적',
     'url':'https://dart.fss.or.kr/report/viewer.do?rcpNo=20250331003552&dcmNo=10488706&eleId=12&offset=102366&length=69841&dtd=dart4.xsd',
     'raw_sha256':'aaaa8f52ebddc9ba0f1158cc7d3d3105938732df16a7526e75ef8ea1061905e9'},
)
PRODUCTION_GWH = {
    'light': dict(zip(('2022','2023','2024','2025'),(11167,8867,3176,3988))),   # 삼척그린파워
    'hadong': dict(zip(('2022','2023','2024','2025'),(22359,16889,19116,18380))), # 하동화력
    'namjeju': dict(zip(('2022','2023','2024','2025'),(909,992,877,884))),       # 남제주화력
}


@lru_cache(maxsize=1)
def _archive():
    grouped = {}
    try:
        raw = PATH.read_bytes()
    except OSError as error:
        raise ValueError('보관된 한국남부발전 월별 굴뚝 배출 파일을 읽을 수 없습니다.') from error
    if sha256(raw).hexdigest()!=DIGEST:
        raise ValueError('한국남부발전 월별 굴뚝 배출 파일의 지문이 검토한 판과 다릅니다.')
    for row in csv.DictReader(StringIO(raw.decode('utf-8'))):
        group = grouped.setdefault((row['facility'],row['month']),{})
        if row['unit'] in group:
            raise ValueError('공개 굴뚝 자료에 같은 시설·호기·월이 중복됩니다.')
        group[row['unit']] = dict(unit=row['unit'],month=row['month'],source_row=int(row['source_row']),
            **{key:int(row[key]) for key in POLLUTANTS})
    return grouped


def observed_period(facility, period):
    """Sum only complete declared monthly/annual boundaries; retain published zero flags."""
    if facility not in FACILITIES:
        return None
    by_month = len(period)==7
    months = (period,) if by_month else tuple(f'{period}-{m:02}' for m in range(1,13))
    _,_,units,_ = FACILITIES[facility]
    groups = [_archive().get(month_key,{}) for month_key in ((facility,month) for month in months)]
    if any(set(group)!=set(units) for group in groups):
        return None
    rows = [group[unit] for group in groups for unit in units]
    totals = {key:sum(row[key] for row in rows) for key in POLLUTANTS}
    by_unit = {unit:{key:sum(group[unit][key] for group in groups) for key in POLLUTANTS} for unit in units}
    zero_rows = sum(not any(row[key] for key in POLLUTANTS) for row in rows)
    partial = [row for row in rows if any(row[key] for key in POLLUTANTS) and not all(row[key] for key in POLLUTANTS)]
    return dict(period=period,totals=totals,by_unit=by_unit,zero_rows=zero_rows,
                partial_zero={key:sum(not row[key] for row in partial) for key in POLLUTANTS},
                rows=[row.copy() for row in rows])
