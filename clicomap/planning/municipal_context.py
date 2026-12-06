"""Descriptive observed PM context, kept separate from policy counterfactuals."""
from calendar import monthrange
from copy import deepcopy
from datetime import date
import math
import re

import pandas as pd

from .documents import fingerprint

VERSION = 'municipal_observation_context_v1'
SCOPED_VERSION = 'municipal_observation_context_scoped_v1'
NOTES = [
    '보관된 시군구 일별 관측 집계의 최근 3개 달력연도를 사용합니다. 월 값은 유효한 일별 값의 평균이며 공식 월평균과 다를 수 있습니다.',
    '실관측으로 표시되고 보간되지 않은 유한한 비음수 값만 사용합니다. 공란·제외일은 0으로 채우거나 선으로 연결하지 않습니다.',
    '지역 집계에 참여한 측정소와 관측 완결성이 달라질 수 있습니다. 고정 측정소 비교·기상보정·정책 인과효과 검증이 아닙니다.',
    '과거 관측은 지역의 배경 정보입니다. 이번 정책의 미시행 기준안·미래 농도 예측·감축 효과로 사용하지 않습니다.',
]


def _number(value):
    try:
        if type(value).__name__ in ('bool','bool_'):return None
        n = float(value)
        return n if math.isfinite(n) and n >= 0 else None
    except (TypeError, ValueError):return None


def _flag(value, wanted):
    # Never treat strings such as "False" or missing values as observation flags.
    return type(value).__name__ in ('bool','bool_') and bool(value) is wanted


def _count(value):
    n = _number(value)
    return int(n) if n is not None and n.is_integer() else None


def _selected_months(periods):
    if not isinstance(periods,list) or not 1<=len(periods)<=3 or any(
            not isinstance(p,str) or not re.fullmatch(r'20\d{2}(?:-(?:0[1-9]|1[0-2]))?',p) for p in periods
    ) or sorted(set(periods))!=periods:
        raise ValueError('서로 다른 세 개 이내의 관측 연도 또는 연·월을 확인하세요.')
    return sorted({month for period in periods for month in (
        [period] if len(period)>4 else [f'{period}-{number:02d}' for number in range(1,13)])})


def _assemble(region, snapshot, source, reason='', *, periods=None):
    if not isinstance(region,str) or not re.fullmatch(r'\d{5}',region):
        raise ValueError('관측 맥락의 시군구 코드를 확인하세요.')
    seen = set()
    for row in snapshot:
        stamp = date.fromisoformat(row['date'])
        if stamp.isoformat()!=row['date'] or stamp in seen:
            raise ValueError('관측 날짜가 잘못되었거나 중복되었습니다.')
        seen.add(stamp)
        if row['status'] not in ('observed','missing','excluded_not_observed','excluded_interpolated','invalid'):
            raise ValueError('관측 포함·제외 상태를 확인하세요.')
        n = _number(row['pm25'])
        if row['status']=='observed':
            if n is None:raise ValueError('사용할 관측값은 유한한 비음수여야 합니다.')
        elif row['pm25'] is not None:raise ValueError('제외된 관측값을 평균에 사용할 수 없습니다.')
        for field in ('station_count','reporting_stations','valid_hours'):
            if row[field] is not None and (type(row[field]) is not int or row[field]<0):
                raise ValueError('관측 집계의 완결성 값을 확인하세요.')
        if row['station_count'] is not None and row['reporting_stations'] is not None and row['station_count']>row['reporting_stations']:
            raise ValueError('유효 측정소 수가 보고 측정소 수보다 많습니다.')
        if row['status']=='observed' and row['station_count']==0:
            raise ValueError('유효 측정소가 없는 날짜를 관측 평균에 사용할 수 없습니다.')
    if snapshot != sorted(snapshot,key=lambda r:r['date']):raise ValueError('관측 날짜 순서를 확인하세요.')
    months=[]
    keys=[]
    if periods is not None:
        keys = _selected_months(periods)
        if any(row['date'][:7] not in keys for row in snapshot):
            raise ValueError('선택한 달력 범위 밖의 관측이 포함됐습니다.')
    elif snapshot:
        first,last = map(lambda r:date.fromisoformat(r['date']), (snapshot[0],snapshot[-1]))
        if first.year < last.year-2:raise ValueError('최근 3개 달력연도 범위를 확인하세요.')
        start = date(last.year-2,1,1)
        for year in range(start.year,last.year+1):
            for month in range(1,13):
                if (year,month)>(last.year,last.month):break
                keys.append(f'{year:04}-{month:02}')
    for key in keys:
        year,month = map(int,key.split('-'))
        rows=[r for r in snapshot if r['date'].startswith(key)]
        valid=[r for r in rows if r['status']=='observed']
        stations=[r['station_count'] for r in valid if r['station_count'] is not None]
        reporting=[r['reporting_stations'] for r in rows if r['reporting_stations'] is not None]
        expected=monthrange(year,month)[1]
        months.append(dict(month=key,pm25=math.fsum(r['pm25'] for r in valid)/len(valid) if valid else None,
            valid_days=len(valid),expected_days=expected,source_days=len(rows),
            coverage=len(valid)/expected,station_min=min(stations) if stations else None,
            station_max=max(stations) if stations else None,
            reporting_min=min(reporting) if reporting else None,reporting_max=max(reporting) if reporting else None))
    sources=sorted({(r['source_file'],r['source_sha256']) for r in snapshot})
    doc=dict(version=VERSION,region=region,available=any(r['status']=='observed' for r in snapshot),
        reason=reason,source=deepcopy(source),snapshot=deepcopy(snapshot),monthly=months,
        sources=[dict(file=f,sha256=h) for f,h in sources],notes=list(NOTES),
        unit='µg/m³',policy_effect=False)
    if periods is not None:
        doc.update(version=SCOPED_VERSION,periods=list(periods))
        doc['notes'][0] = '지정한 연도·월이 보관 자료와 겹치는 일별 관측을 사용합니다. 월 값은 유효일 평균입니다.'
    doc['seal']=fingerprint(doc)
    return doc


def unavailable(region, reason, source=None):
    return _assemble(region,[],source or {},str(reason))


def build(daily, region, source, *, periods=None):
    required={'sgg_code','date','pm25','is_real','is_interpolated'}
    if not required<=set(daily):
        return unavailable(region,'실관측·보간 여부를 확인할 열이 없어 과거 관측을 표시하지 않습니다.',source)
    part=daily.loc[daily.sgg_code.astype(str).str.removesuffix('.0').str.zfill(5).eq(region)].copy()
    if part.empty:return unavailable(region,'이 지역의 보관 관측 자료가 없습니다. 다른 지역 평균으로 대체하지 않습니다.',source)
    part['date']=pd.to_datetime(part.date,errors='raise')
    if part.date.isna().any() or part.date.dt.tz is not None or part.date.dt.normalize().ne(part.date).any():
        raise ValueError('관측의 일별 날짜를 확인하세요.')
    if part.date.duplicated().any():raise ValueError('같은 지역·날짜의 관측이 중복되어 있습니다.')
    end=part.date.max()
    allowed=part.date.ge(pd.Timestamp(end.year-2,1,1)) if periods is None else part.date.dt.strftime('%Y-%m').isin(
        _selected_months(periods))
    part=part.loc[allowed].sort_values('date')
    snapshot=[]
    for row in part.to_dict('records'):
        value=_number(row['pm25'])
        status=('excluded_not_observed' if not _flag(row['is_real'],True) else
                'excluded_interpolated' if not _flag(row['is_interpolated'],False) else
                'missing' if pd.isna(row['pm25']) else 'invalid' if value is None else 'observed')
        snapshot.append(dict(date=row['date'].date().isoformat(),pm25=value if status=='observed' else None,status=status,
            station_count=_count(row.get('station_count')),reporting_stations=_count(row.get('reporting_stations')),valid_hours=_count(row.get('valid_hours')),
            source_file=str(row.get('source_file') or ''),source_sha256=str(row.get('source_sha256') or '')))
    return _assemble(region,snapshot,source,'' if any(r['status']=='observed' for r in snapshot) else '포함 기준을 충족한 실관측값이 없습니다.',
                     periods=periods)


def validate(context, region=None):
    unsigned=deepcopy(context);seal=unsigned.pop('seal',None)
    if fingerprint(unsigned)!=seal or context.get('version') not in (VERSION,SCOPED_VERSION):
        raise ValueError('과거 관측 맥락 기록이 변경되었습니다.')
    if region is not None and context['region']!=region:
        raise ValueError('정책 지역과 과거 관측 지역이 다릅니다.')
    periods = context['periods'] if context['version']==SCOPED_VERSION else None
    if _assemble(context['region'],context['snapshot'],context['source'],context['reason'],periods=periods)!=context:
        raise ValueError('과거 관측 집계가 저장된 일별 값과 다릅니다.')
    return context
