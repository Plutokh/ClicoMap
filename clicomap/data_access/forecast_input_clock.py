"""Portable frozen availability experiment; raw-to-CQR replay before use."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import DataPaths,REPOSITORY

FILES=('evidence.json','model-protocol.json','raw_quantiles.parquet','paired_forecasts.parquet','calibration.json','cost.json')
METHODS={'timestral_pm':'Timestral PM 단독·연구 보정','boosted_pm':'PM 비선형 회귀·연구 보정',
         'ridge_pm':'PM 선형 회귀·연구 보정','persistence':'최신 관측 유지·연구 보정'}


def source_revision(paths=None):
    paths=paths or DataPaths.from_environment()
    directory=REPOSITORY/'data/forecast_input_clock/2026-11-05' if paths.data_root==(REPOSITORY/'clicomap/data').resolve() else paths.processed/'forecast_input_clock'
    signature=tuple((name,sha256((directory/name).read_bytes()).hexdigest()) for name in FILES)
    return str(directory),signature,sha256(Path(__file__).read_bytes()).hexdigest()


def load(paths=None):
    frame,lineage,cost=_verified(*source_revision(paths))
    return frame.copy(deep=True),deepcopy(lineage),deepcopy(cost)


@lru_cache(maxsize=2)
def _verified(directory,signature,code_hash):
    directory=Path(directory);hashes=dict(signature)
    read=lambda name:json.loads((directory/name).read_text(encoding='utf-8'))
    evidence=read('evidence.json');p=read('model-protocol.json')
    if evidence['version']!='forecast_input_clock_evidence_v1' or set(evidence['files'])!=set(FILES)-{'evidence.json'}:
        raise ValueError('자료 시점 비교의 근거 형식이 다릅니다.')
    for name,expected in evidence['files'].items():
        if hashes[name]!=expected:raise ValueError('자료 시점 비교의 원자료가 변경되었습니다: '+name)
    if p['version']!='pm_observation_lag_stress_v1' or p['train_end']!='2024-06-30' or p['calibration']!=['2024-07-01','2024-12-31'] or p['horizons']!=[1,2]:
        raise ValueError('자료 시점 연구의 학습·보정·예측 간격을 확인하세요.')
    if any(evidence[key] is not False for key in ('publication_times_verified','pretraining_overlap_verified','parameter_updates_during_packaging','default_model_changed','policy_causal_effect_validated')) or evidence['retrospective'] is not True:
        raise ValueError('후향 연구의 가정·검증 범위가 다릅니다.')
    raw=pd.read_parquet(directory/'raw_quantiles.parquet');ledger=pd.read_parquet(directory/'paired_forecasts.parquet')
    id_columns=['region','date','period','observed','previous','training_p80']
    if raw.duplicated(['region','date','horizon','model']).any() or ledger.duplicated(['region','date','horizon','model']).any():
        raise ValueError('중복된 예측·관측 비교 행입니다.')
    if set(raw.model)!=set(METHODS) or set(ledger.model)!=set(METHODS) or set(raw.horizon)!={1,2} or set(ledger.horizon)!={1,2}:
        raise ValueError('비교할 방법·입력 시점이 누락되었습니다.')
    if set(raw.split)!={'calibration','evaluation'} or not np.isfinite(raw[['observed','previous','training_p80','q05','q50','q95']]).all().all() or raw[['q05','q50','q95']].lt(0).any().any():
        raise ValueError('유효하지 않은 원시 예측입니다.')
    corrections=read('calibration.json');cal_lookup={(r['horizon'],r['model'],r['region']):r for r in corrections}
    if len(cal_lookup)!=len(corrections) or len(cal_lookup)!=200:raise ValueError('지역·모델·간격별 보정이 누락되었습니다.')
    reference=None
    for (h,model),part in raw.groupby(['horizon','model']):
        c=part.loc[part.split.eq('calibration')];q=part.loc[part.split.eq('evaluation')]
        if not c.date.between(*p['calibration']).all() or not q.date.between('2025-01-01','2026-10-31').all() or len(c)!=4456 or len(q)!=16166:
            raise ValueError('학습 밖 비교·보정 날짜가 다릅니다.')
        identity=q[id_columns].sort_values(['region','date']).reset_index(drop=True)
        if reference is None:reference=identity
        elif not reference.equals(identity):raise ValueError('방법·시점별 비교 대상이 다릅니다.')
        for region,cal in c.groupby('region'):
            score=np.maximum.reduce([cal[['q05','q50','q95']].min(axis=1).to_numpy()-cal.observed.to_numpy(),
                cal.observed.to_numpy()-cal[['q05','q50','q95']].max(axis=1).to_numpy(),np.zeros(len(cal))])
            if len(cal)<60:raise ValueError('보정 날짜가 부족합니다.')
            amount=float(np.sort(score)[math.ceil((len(cal)+1)*.9)-1]);record=cal_lookup[(h,model,region)]
            if record['calibration_pairs']!=len(cal) or abs(record['padding']-amount)>1e-10:raise ValueError('구간 보정 재계산이 다릅니다.')
            rows=q.loc[q.region.eq(region)].sort_values('date').reset_index(drop=True)
            actual=ledger.loc[ledger.horizon.eq(h)&ledger.model.eq(model)&ledger.region.eq(region)].sort_values('date').reset_index(drop=True)
            if not rows[id_columns].equals(actual[id_columns]):raise ValueError('예측 범위와 관측 날짜가 다릅니다.')
            expected=np.column_stack([rows.q50,np.maximum(0,rows[['q05','q50','q95']].min(axis=1)-amount),rows[['q05','q50','q95']].max(axis=1)+amount])
            if not np.allclose(expected,actual[['predicted','lower','upper']],rtol=0,atol=1e-10):raise ValueError('예측값·범위의 원자료 재생이 다릅니다.')
    if reference.region.nunique()!=25 or reference.date.nunique()!=669:raise ValueError('검증 공간·날짜 범위가 다릅니다.')
    cost=read('cost.json')
    if {(r['horizon'],r['model']) for r in cost['records']}!={(h,m) for h in (1,2) for m in METHODS}:raise ValueError('모델 비용 비교가 누락되었습니다.')
    lineage=dict(version=evidence['version'],local_fitting_end='2024-06-30',calibration_end='2024-12-31',eligible_dates=evidence['eligible_dates'],
        observation_clock_assumed=True,publication_times_verified=False,pretraining_overlap_verified=False,outer_periods_previously_inspected=True,
        default_model_changed=False,policy_causal_effect_validated=False,source_hashes=hashes,reader_contract='raw_to_cqr_replay_v1',
        model_protocol_sha256=hashes['model-protocol.json'],research_sources=evidence['sources'])
    return ledger,lineage,cost
