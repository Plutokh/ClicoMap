"""Reviewed subset of the KOWEPO unit-month generation and emissions workbook."""

import csv
from functools import lru_cache
from hashlib import sha256
from io import StringIO

from .paths import REPOSITORY
from .power_stack_history import POLLUTANTS


SOURCE = {
    'title':'한국서부발전 대기오염물질 배출현황 및 발전량 · 2025년 6월판',
    'url':'https://www.data.go.kr/data/15099592/fileData.do',
    'raw_sha256':'e639d836608b1686b76b86b180ba0534823be77885c1a4fe998aeddac39f98f6',
    'locator':'발전소·호기·연월별 발전량(MWh) 및 총먼지·NOx·SOx(원본 톤)',
}
START,END = '2022-07','2025-06'
FACILITIES = {
    'taean':('태안발전본부','태안군','태안',(*(f'{i}호기' for i in range(1,11)),'IGCC')),
    'seo_incheon':('서인천발전본부','서구','서인천',tuple(f'복합 {i}CC' for i in range(1,9))),
    'gunsan_power':('군산발전본부','군산시','군산',('복합 CC',)),
    'gimpo_power':('김포발전본부','김포시','김포',('열병합',)),
    'pyeongtaek_power':('평택발전본부','평택시','평택',('기력 1호기','기력 2호기','기력 3호기','기력 4호기','복합 1CC','복합 2CC')),
}
PATH = REPOSITORY/'data/power_stack_history/2026-11-22/kowepo-unit-month.csv'
DIGEST = '7b599878ec37d836d783e97c79b44b6452b48b678d3f5468b215ec809b92f4b6'


@lru_cache(maxsize=1)
def _archive():
    try:
        blob = PATH.read_bytes()
    except OSError as error:
        raise ValueError('보관된 한국서부발전 호기·월 자료를 읽을 수 없습니다.') from error
    if sha256(blob).hexdigest()!=DIGEST:
        raise ValueError('한국서부발전 호기·월 자료가 검토한 판과 다릅니다.')
    result = {}
    for row in csv.DictReader(StringIO(blob.decode('utf-8'))):
        key = row['site'],row['month'],row['unit']
        result[key] = dict(month=row['month'],unit=row['unit'],source_row=int(row['source_row']),
                           **{field:int(row[field]) if row[field] else None for field in ('mwh',*POLLUTANTS)})
    return result


def observed_period(site,period,unit):
    """Use the same explicit unit roster for generation and each pollutant."""
    months = (period,) if len(period)==7 else tuple(f'{period}-{m:02}' for m in range(1,13))
    units = (unit,) if unit else FACILITIES[site][3]
    archive = _archive()
    rows = [archive.get((site,month,code),dict(month=month,unit=code,source_row=None,mwh=None,
                                             **dict.fromkeys(POLLUTANTS))) for month in months for code in units]
    coverage = {field:sum(r[field] is not None for r in rows) for field in ('mwh',*POLLUTANTS)}
    totals = {field:sum(r[field] for r in rows if r[field] is not None) if count else None
              for field,count in coverage.items()}
    return dict(period=period,rows=rows,coverage=coverage,totals=totals,expected=len(rows))
