"""Portable six-region evidence; raw CQR and frozen weather replay before use."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import DataPaths, REPOSITORY

REGIONS = {'31140': '울산 남구', '26440': '부산 강서구', '26290': '부산 남구',
           '44270': '충남 당진시', '46130': '전남 여수시', '44825': '충남 태안군'}
METHODS = {'timestral_pm': 'Timestral PM·연구 보정', 'boosted_pm': '6지역 PM 비선형 회귀·연구 보정',
           'ridge_pm': '지역별 PM 선형 회귀·연구 보정', 'persistence': '최신 관측 유지·연구 보정',
           'selected_weather': '기존 기상 선택·저장 범위'}
START, END = '2025-01-01', '2026-04-30'
FILES = ('evidence.json', 'protocol.json', 'raw-quantiles.parquet', 'paired-forecasts.parquet',
         'calibration.json', 'cost.json', 'pm-daily.parquet', 'legacy-weather.parquet')


def supports(region): return region in REGIONS or region == 'SIX_CASES'


def source_revision(paths=None):
    paths = paths or DataPaths.from_environment()
    directory = (REPOSITORY / 'data/regional_forecast_service/2026-11-05' if paths.data_root == (REPOSITORY / 'clicomap/data').resolve()
                 else paths.processed / 'regional_forecast')
    return str(directory), tuple((name, sha256((directory / name).read_bytes()).hexdigest()) for name in FILES), sha256(Path(__file__).read_bytes()).hexdigest()


def load(paths=None):
    frame, lineage, cost = _verified(*source_revision(paths))
    return frame.copy(deep=True), deepcopy(lineage), deepcopy(cost)


@lru_cache(maxsize=2)
def _verified(directory, signature, code_hash):
    directory = Path(directory); hashes = dict(signature)
    read = lambda name: json.loads((directory / name).read_text(encoding='utf-8'))
    evidence, protocol = read('evidence.json'), read('protocol.json')
    if evidence['version'] != 'regional_forecast_evidence_v1' or set(evidence['files']) != set(FILES)-{'evidence.json'}:
        raise ValueError('지역 예측 근거 패키지 형식을 확인하세요.')
    if any(evidence[key] is not False for key in ('parameter_updates_during_packaging','default_model_changed','policy_causal_effect_validated')):
        raise ValueError('근거 포장의 학습·운영·인과효과 범위를 확인하세요.')
    for name, expected in evidence['files'].items():
        if hashes[name] != expected: raise ValueError('지역 예측 원자료가 변경되었습니다: '+name)
    if (protocol['version'] != 'six_regional_pm_validation_v1' or protocol['regions'] != REGIONS
            or protocol['train_end'] != '2024-06-30' or protocol['calibration'] != ['2024-07-01', '2024-12-31']
            or protocol['horizons'] != [1, 2] or protocol['models'] != ['persistence', 'ridge_pm', 'hgb_pm', 'timestral_pm']):
        raise ValueError('지역·모델·학습·보정 경계가 등록 연구와 다릅니다.')
    for flag in ('source_publication_times_verified', 'pretraining_overlap_verified', 'blind_validation', 'spatial_holdout', 'model_default_changed', 'policy_causal_effect_validated'):
        if protocol[flag] is not False: raise ValueError('후향 검토의 검증 범위를 확인하세요.')
    raw = pd.read_parquet(directory / 'raw-quantiles.parquet')
    ledger = pd.read_parquet(directory / 'paired-forecasts.parquet')
    observations = pd.read_parquet(directory / 'pm-daily.parquet')
    old = pd.read_parquet(directory / 'legacy-weather.parquet')
    identity = ['region', 'date', 'period', 'observed', 'previous', 'training_p80']
    if (raw.duplicated(['region', 'date', 'horizon', 'model']).any() or ledger.duplicated(['region', 'date', 'horizon', 'model']).any()
            or observations.duplicated(['sgg_code', 'date']).any()):
        raise ValueError('중복된 지역 예측·관측 행입니다.')
    if (len(raw) != 32072 or len(ledger) != 26145 or len(old) != 2905
            or set(raw.region) != set(REGIONS) or set(ledger.region) != set(REGIONS)
            or set(raw.model) != {'persistence', 'ridge_pm', 'hgb_pm', 'timestral_pm'}):
        raise ValueError('등록된6지역의 비교 대상이 다릅니다.')
    values = raw[['observed', 'previous', 'training_p80', 'q05', 'q50', 'q95']].to_numpy(float)
    if not np.isfinite(values).all() or (values < 0).any() or set(raw.split) != {'calibration', 'evaluation'}:
        raise ValueError('원시 예측의 물리값·보정 구분을 확인하세요.')
    corrections = read('calibration.json')
    lookup = {(r['horizon'], r['model'], r['region']): r for r in corrections}
    if len(lookup) != 48 or len(corrections) != 48: raise ValueError('지역·방법·간격별 보정이 누락되었습니다.')
    reference = None
    for (h, model), part in raw.groupby(['horizon', 'model']):
        if h not in (1, 2): raise ValueError('지원하지 않는 입력 시점입니다.')
        cal = part.loc[part.split.eq('calibration')]; evaluation = part.loc[part.split.eq('evaluation')]
        if (len(cal) != 1104 or len(evaluation) != 2905 or not cal.date.between(*protocol['calibration']).all()
                or not evaluation.date.between(START, END).all()):
            raise ValueError('보정·평가 기간 또는 표본 수가 다릅니다.')
        keys = evaluation[identity].sort_values(['region', 'date']).reset_index(drop=True)
        if reference is None: reference = keys
        elif not reference.equals(keys): raise ValueError('모델·입력 시점의 평가 대상이 다릅니다.')
        for region, c in cal.groupby('region'):
            error = np.maximum.reduce([c[['q05', 'q50', 'q95']].min(axis=1).to_numpy()-c.observed.to_numpy(),
                c.observed.to_numpy()-c[['q05', 'q50', 'q95']].max(axis=1).to_numpy(), np.zeros(len(c))])
            amount = float(np.sort(error)[math.ceil((len(c)+1)*.9)-1])
            record = lookup[(h, model, region)]
            if len(c) < 60 or record['n'] != len(c) or abs(record['padding']-amount) > 1e-10:
                raise ValueError('지역별 구간 보정 재계산이 다릅니다.')
            rows = evaluation.loc[evaluation.region.eq(region)].sort_values('date').reset_index(drop=True)
            actual = ledger.loc[ledger.region.eq(region) & ledger.horizon.eq(h) & ledger.model.eq(model)].sort_values('date').reset_index(drop=True)
            if not rows[identity].equals(actual[identity]): raise ValueError('지역 예측·관측 날짜가 다릅니다.')
            expected = np.column_stack([rows.q50, np.maximum(0, rows[['q05', 'q50', 'q95']].min(axis=1)-amount), rows[['q05', 'q50', 'q95']].max(axis=1)+amount])
            if not np.allclose(expected, actual[['predicted', 'lower', 'upper']], rtol=0, atol=1e-10):
                raise ValueError('지역 예측·범위 원자료 재생이 다릅니다.')
    legacy = ledger.loc[ledger.model.eq('selected_weather')].sort_values(['region', 'date']).reset_index(drop=True)
    if not legacy.horizon.eq(1).all() or not legacy[identity].equals(reference): raise ValueError('기존 기상 모형의 평가 날짜가 다릅니다.')
    if not legacy.equals(old[legacy.columns].sort_values(['region', 'date']).reset_index(drop=True)):
        raise ValueError('기존 기상 선택의 저장 예측·범위가 다릅니다.')
    truth = observations.set_index(['sgg_code', 'date']).pm25
    for row in reference.itertuples():
        y = truth.get((row.region, row.date), np.nan)
        previous = truth.get((row.region, row.date-pd.Timedelta(days=1)), np.nan)
        older = truth.get((row.region, row.date-pd.Timedelta(days=2)), np.nan)
        if not np.isfinite([y, previous, older]).all() or y != row.observed or previous != row.previous:
            raise ValueError('실제 관측과 비교 대상일의 원장이 다릅니다.')
    if set(ledger.model) != set(raw.model) | {'selected_weather'}: raise ValueError('등록되지 않은 비교 방법입니다.')
    physical = ledger[['observed', 'predicted', 'lower', 'upper']].to_numpy(float)
    if not np.isfinite(physical).all() or (physical < 0).any() or ledger.lower.gt(ledger.predicted).any() or ledger.predicted.gt(ledger.upper).any():
        raise ValueError('유효하지 않은 지역 예측범위입니다.')
    cost = read('cost.json')
    if {(r['horizon'], r['model']) for r in cost['records']} != {(h, m) for h in (1, 2) for m in METHODS if m != 'selected_weather'}:
        raise ValueError('실측 추론시간의 방법·시점이 다릅니다.')
    lineage = dict(version=evidence['version'], reader_contract='regional_raw_cqr_frozen_weather_v1',
        local_fitting_end='2024-06-30', calibration_end='2024-12-31', publication_times_verified=False,
        pretraining_overlap_verified=False, outer_periods_previously_inspected=True, default_model_changed=False,
        policy_causal_effect_validated=False, regression_training_geographies=list(REGIONS),
        source_hashes=hashes, research_sources=evidence['sources'], regions=REGIONS,
        period=[START, END], legacy_weather_horizons=[1], cost_unmeasured_models=['selected_weather'])
    return ledger.replace({'model': {'hgb_pm': 'boosted_pm'}}), lineage, cost
