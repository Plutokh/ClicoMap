"""Reuse preserved AirKorea station-day files for a common-code time series.

Descriptive context only. No causal attribution, interpolation, CTM bias
correction or assumption that a stable code proves unchanged station location.
"""
from calendar import monthrange, isleap
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from scripts.research.build_regional_iam_evidence import REGIONS, ROOT, DEST


def summarize(frame, start_year=2019, end_year=2022):
    frame = frame.copy()
    frame['date'] = pd.to_datetime(frame['date'])
    frame = frame[frame.date.dt.year.between(start_year, end_year)]
    if frame.duplicated(['station_code','date']).any():
        raise ValueError('Duplicate station-day observations')
    frame['month'] = frame.date.dt.strftime('%Y-%m')
    prefix_map = {prefix:code for code, values in REGIONS.items() for prefix in values[2]}
    frame['region'] = frame.sgg_code.astype(str).str[:2].map(prefix_map)
    # Reject codes that move between administrative areas; missing historical
    # siting metadata is retained as a limitation even for the remaining codes.
    stable = frame.groupby('station_code').sgg_code.nunique()
    frame = frame[frame.station_code.isin(stable[stable.eq(1)].index)]
    frame = frame[(frame.valid_hours >= 18) & frame.pm25.notna() & frame.pm25.ge(0) & frame.pm25.lt(float('inf')) & frame.region.notna()]
    months = [f'{year:04}-{month:02}' for year in range(start_year,end_year+1) for month in range(1,13)]
    frame = frame[frame.month.isin(months)]
    stats = frame.groupby(['region','station_code','month']).pm25.agg(['count','mean']).reset_index()
    stats['expected'] = stats.month.map(lambda m:monthrange(int(m[:4]),int(m[5:]))[1])
    annual=frame.groupby(['station_code',frame.date.dt.year]).size().reset_index(name='days')
    annual['expected']=annual['date'].map(lambda year:366 if isleap(year) else 365)
    annual_count=annual[annual.days >= annual.expected*.75].groupby('station_code').size()
    annual_codes=set(annual_count[annual_count.eq(end_year-start_year+1)].index)
    eligible = stats[(stats['count'] >= stats.expected*.5) & stats.station_code.isin(annual_codes)]
    count = eligible.groupby('station_code').month.nunique()
    codes = set(count[count.eq(len(months))].index)
    stats = stats[stats.station_code.isin(codes)]
    monthly = []
    coverage = []
    for code in REGIONS:
        part = stats[stats.region.eq(code)]
        station_codes = sorted(part.station_code.astype(str).unique().tolist())
        coverage.append(dict(region=code,station_count=len(station_codes),station_codes=station_codes))
        for month in months:
            rows=part[part.month.eq(month)]
            monthly.append(dict(region=code,month=month,station_count=len(rows),
                observed_pm25_ug_m3=float(rows['mean'].mean()) if len(rows) else None,
                observed_station_days=int(rows['count'].sum()),
                expected_station_days=int(rows.expected.sum())))
    return dict(period=[months[0],months[-1]],monthly=monthly,coverage=coverage,
        aggregation='equal_station_weighted_monthly_means_common_station_codes',
        selection=f'each year >=75% and each month >=50% valid days; each valid day >=18 hours; all {len(months)} months; stable sgg code',
        policy_effect=False, independently_validates_ctm=False,
        notes=['동일 측정소 코드·동일 행정구역을 유지한 관측 맥락입니다. 측정소 이전·기기 변경 이력은 미확보입니다.',
               '매년 유효일 75%·매월 50% 이상인 공통 코드를 선택한 설명용 집계입니다. 공식 월평균·연평균 산출 또는 정책효과 검정이 아닙니다.',
               '공개 연구의 462개 측정소와 동일한 집합이 아닙니다. 연구 모사값과 빼서 편향이나 RMSE를 계산하지 않습니다.',
               '기상·국외유입·활동 변화가 섞인 관측 추세이며 국내 정책의 인과효과로 해석하지 않습니다.'])


def main():
    source_dir=ROOT/'clicomap/data/processed/pm_partitions'
    files=sorted(p for p in source_dir.glob('*_stations.parquet') if 2019<=int(p.name[:4])<=2022)
    if len(files)!=48:
        raise ValueError('Expected exactly 48 preserved monthly station partitions')
    parts=[];sources=[]
    for path in files:
        parts.append(pd.read_parquet(path))
        sources.append(dict(path=path.relative_to(ROOT).as_posix(),sha256=sha256(path.read_bytes()).hexdigest()))
    result=summarize(pd.concat(parts,ignore_index=True))
    result['sources']=sources
    result['url']='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'
    (DEST/'observations.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print([(r['region'],r['station_count']) for r in result['coverage']])
    print(len(result['monthly']),'regional months; no source overwritten')


if __name__=='__main__':
    main()
