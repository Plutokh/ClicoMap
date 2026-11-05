"""Portable, scoped historical forecast answers; no new forecast is fabricated."""
from copy import deepcopy
from datetime import date, timedelta
import math

from clicomap.planning.documents import fingerprint

LIMITATIONS = [
    '과거 재현 자료입니다. 현재 날짜의 실시간 예보나 공식 발령 판단이 아닙니다.',
    '중심은 기존 모델, 범위는 과거 96일 PM 자료의 Timestral 예측을 결합했습니다. 당시 관측·기상 자료의 실제 이용 가능 시각은 미검증입니다.',
    '목표 90% 범위는 이 날짜의 고농도 확률이 90%라는 뜻이 아닙니다. 정책으로 인한 농도 감축·건강편익으로 환산하지 않습니다.',
]


def build_result(document, question):
    d = deepcopy(document)
    if d.get('version') != 'historical_pm_outlook_v1' or d.get('live_forecast') is not False:
        raise ValueError('과거 전망의 적용 범위를 확인하세요.')
    target = date.fromisoformat(d['target_date'])
    if date.fromisoformat(d['issue_date']) != target-timedelta(days=1):
        raise ValueError('전망 기준일과 대상일이 다릅니다.')
    row = d['forecast']
    for key in ('center','lower','upper','previous'):
        if type(row[key]) not in (int,float) or not math.isfinite(row[key]) or row[key] < 0:
            raise ValueError('전망 숫자의 범위를 확인하세요.')
    if not row['lower'] <= row['center'] <= row['upper']:
        raise ValueError('전망 범위의 순서를 확인하세요.')
    observed = row['observed']
    if observed is not None and (type(observed) not in (int,float) or not math.isfinite(observed) or observed < 0):
        raise ValueError('실제 관측값을 확인하세요.')
    history_dates = [x['date'] for x in d['history']]
    if len(set(history_dates)) != len(history_dates) or history_dates != sorted(history_dates):
        raise ValueError('과거 관측의 날짜 순서를 확인하세요.')
    if any(date.fromisoformat(x) >= target for x in history_dates):
        raise ValueError('예측 입력 기간에 목표일 관측을 넣을 수 없습니다.')
    for item in d['history']:
        v = item['pm25']
        if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or v < 0):
            raise ValueError('과거 관측값을 확인하세요.')
    if not d['history'] or d['history'][-1] != dict(date=d['issue_date'],pm25=row['previous']):
        raise ValueError('기준일 관측과 전망의 전일 입력이 다릅니다.')
    if not isinstance(d.get('source_files'),dict) or set(d['source_files']) != {'forecast_days.parquet','observations.parquet'}:
        raise ValueError('과거 전망의 원자료를 확인하세요.')
    summary = (f"과거 재현 · {d['region_name']}의 {d['target_date']} PM2.5 예상 농도는 {row['center']:.1f}µg/m³, "
               f"목표 90% 범위는 {row['lower']:.1f}–{row['upper']:.1f}µg/m³입니다.")
    if observed is not None:
        summary += f" 실제 관측은 {observed:.1f}µg/m³로 범위 {'안' if row['lower']<=observed<=row['upper'] else '밖'}에 있었습니다."
    else:
        summary += ' 이 대상일의 유효 실제 관측은 보유 검증 원장에 없습니다.'
    metrics = [dict(label='예상 농도',value=row['center'],unit='µg/m³',basis='기존 모델의 과거 재현'),
               dict(label='예상 하한',value=row['lower'],unit='µg/m³',basis='Timestral 결합 범위'),
               dict(label='예상 상한',value=row['upper'],unit='µg/m³',basis='Timestral 결합 범위')]
    if observed is not None:
        metrics.append(dict(label='실제 관측',value=observed,unit='µg/m³',basis='채점용 관측 · 예측 입력과 분리'))
    inputs = [dict(label=k,value=v,unit='',basis='사용자 선택·보유 원장',source='검증된 과거 전망 원장')
              for k,v in [('지역',d['region_name']),('관측 기준일',d['issue_date']),('예측 대상일',d['target_date'])]]
    result = dict(kind='forecast',title='과거 농도 전망과 실제 관측',summary=summary,metrics=metrics,
                  rows=[],inputs=inputs,document=d,limitations=LIMITATIONS.copy(),curve=d['history'],
                  adapter_request=dict(question=question,fields=dict(region=d['region'],target_date=d['target_date'])))
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    expected = build_result(result['document'],result['adapter_request']['question'])
    if expected != result:
        raise ValueError('전망 결과와 보관한 입력이 다릅니다.')
    from clicomap.data_access.paths import DataPaths
    from clicomap.data_access.pm_outlook import load_outlook
    d = result['document']
    tables = load_outlook(DataPaths.from_environment())
    replay = from_tables(*tables,d['region'],d['region_name'],d['target_date'],result['adapter_request']['question'])
    if replay != result:
        raise ValueError('전망 결과와 실제 보유 원장이 다릅니다.')


def from_tables(forecasts, observations, evaluation, region, region_name, target_date, question):
    import pandas as pd
    target = pd.Timestamp(target_date)
    selected = forecasts.loc[forecasts.region.eq(region)&forecasts.date.eq(target)]
    if len(selected) != 1:
        raise ValueError('선택한 지역·대상일의 검증된 전망이 없습니다.')
    row = selected.iloc[0]
    calendar = pd.date_range(target-pd.Timedelta(days=30),target-pd.Timedelta(days=1))
    history = observations.loc[observations.region.eq(region)].set_index('date').pm25.reindex(calendar)
    finite = lambda x: None if pd.isna(x) else float(x)
    doc = dict(version='historical_pm_outlook_v1',live_forecast=False,region=region,region_name=region_name,
               issue_date=(target-pd.Timedelta(days=1)).date().isoformat(),target_date=target.date().isoformat(),
               forecast=dict(center=float(row.center),lower=float(row.hybrid_lower),upper=float(row.hybrid_upper),
                             previous=float(row.previous),observed=finite(row.observed)),
               history=[dict(date=k.date().isoformat(),pm25=finite(v)) for k,v in history.items()],
               source_files={k:evaluation['files'][k] for k in ('forecast_days.parquet','observations.parquet')})
    return build_result(doc,question)
