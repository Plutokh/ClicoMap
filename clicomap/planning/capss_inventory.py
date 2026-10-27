"""Pure request checks and notices for the admitted2020 reported inventory."""
from hashlib import sha256
import json
import pandas as pd

YEAR = 2020
BAD_WORKBOOK_SHA256 = '48252b291e5d5dbe386328eeee4fb2e0815b2c1aad28d1e3e522ca2315cc75e9'
COLUMNS = ('nox_tpy', 'sox_tpy', 'pm25_tpy', 'voc_tpy', 'nh3_tpy')
KEYS = ('source_region', 'sgg_code', 'year', 'sector')
COUNTS = tuple(c + s for c in COLUMNS for s in ('_reported_cells', '_blank_cells', '_zero_cells'))
ROW_COLUMNS = (*KEYS, *COLUMNS, *COUNTS, 'source_rows')
NOTICE = ('2020년 CAPSS는 공식 상세자료의 보고값 소계로 교정했습니다. 하위 빈칸·미배분 해상 배출은 '
          '유지하며 빈칸을 실제 무배출로 해석하지 않습니다. 인벤토리 추정·정책 비율 가정이며 현장 실측 감축량이 아닙니다.')
MISSING = '2020년 교정 배출자료가 없습니다. 2019년과 본문이 중복된 기존 2020년 자료는 계산에 사용하지 않습니다.'


def canonical_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)+'\n').encode()


def row_identity(frame):
    rows=[]
    for row in frame.sort_values(['source_region','sector']).to_dict('records'):
        item={}
        for col in ROW_COLUMNS:
            value=row[col]
            item[col]=None if pd.isna(value) else int(value) if col in (*COUNTS,'year','source_rows') else value
        rows.append(item)
    return sha256(canonical_bytes(rows)).hexdigest()


def validate_request(request,frame):
    if request['workflow']!='emissions' or request['base_year']!=YEAR:return []
    if {'year','source_sha256'}<=set(frame) and (
            frame.year.eq(YEAR)&frame.source_sha256.eq(BAD_WORKBOOK_SHA256)).any():
        raise ValueError(MISSING)
    context=frame.attrs.get('capss_2020',{})
    if context.get('status')=='quarantined':raise ValueError(MISSING)
    if context.get('status')=='reported_subtotals':
        if context.get('rows_sha256')!=row_identity(frame.loc[frame.year.eq(YEAR)]):
            raise ValueError('2020년 CAPSS 교정 소계·빈칸 정보가 불러온 후 변경되었습니다.')
        return [NOTICE]
    return []


def source_label(versions,year):
    item=versions.get('capss_inventory_2020',{})
    if year==YEAR and isinstance(item,dict) and item.get('status')=='reported_subtotals':
        return 'CAPSS 2020 공식 상세자료 보고값 소계 · '+item['source_url']
    return None
