"""Verified PM revision replay and comparison, independent of the frozen baseline."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .replay_predictions import digest,code_digest,REPOSITORY

ROOT=REPOSITORY/'data/pm_model_revision/2026-10-14'
MANIFEST=ROOT/'evaluation.json'
PLOT_FIELDS=('pm25_revision','pm25_revision_lower','pm25_revision_upper','revision_error')
META_FIELDS=('revision_model','revision_input_date','revision_train_end','revision_calibration_end','revision_status')
SIGNALS={'state_pm_late6_lag1':'revision_late6','state_pm_early6_lag1':'revision_early6',
         'pm_lag_1':'revision_prior_daily','neighbor_pm25@1':'revision_prior_neighbor',
         'late6_minus_prior_daily':'revision_late_daily_gap'}


def revisions(data_root):
    """All hashed dependencies also participate in the UI cache identity."""
    from clicomap.utils.file_revision import file_revision
    paths=[MANIFEST]
    try:
        meta=json.loads(MANIFEST.read_text(encoding='utf-8'))
        paths.extend(ROOT/name for name in meta['outputs'])
        paths.extend(Path(data_root)/item['path'] for item in meta['input_hashes'].values())
        paths.extend(REPOSITORY/name for name in meta['source_code_sha256'])
    except (OSError,ValueError,KeyError):
        pass
    return tuple(file_revision(path) for path in paths)


def load_bundle(data_root):
    meta=json.loads(MANIFEST.read_text(encoding='utf-8'))
    if meta['version']!='pm_revision_v1' or meta['production_enabled'] is not False or meta['policy_effect_validated'] is not False:
        raise ValueError('보완 모형의 평가 범위를 확인하지 못했습니다.')
    for name,item in meta['outputs'].items():
        if digest(ROOT/name)!=item['sha256']:
            raise ValueError('보완 분석 결과가 출처 기록과 다릅니다.')
    for item in meta['input_hashes'].values():
        if digest(Path(data_root)/item['path'])!=item['sha256']:
            raise ValueError('현재 입력 자료가 보완 분석의 자료와 다릅니다.')
    for name,expected in meta['source_code_sha256'].items():
        if code_digest(REPOSITORY/name)!=expected:
            raise ValueError('보완 분석 코드가 출처 기록과 다릅니다.')
    return meta


def validate_events(frame):
    frame=frame.copy(deep=True)
    frame['sgg_code']=frame.sgg_code.astype(str).str.zfill(5)
    for key in ('date','input_date','train_end','calibration_end'):
        frame[key]=pd.to_datetime(frame[key],errors='coerce')
    if frame.date.isna().any() or frame.duplicated(['sgg_code','date']).any():
        raise ValueError('보완 원장의 날짜·지역이 없거나 중복되었습니다.')
    for key in ('observed','baseline','revision','revision_lower','revision_upper'):
        frame[key]=pd.to_numeric(frame[key],errors='coerce')
        if (frame[key].notna()&(~np.isfinite(frame[key])|frame[key].lt(0))).any():
            raise ValueError('보완 추정·범위가 유효하지 않습니다.')
    present=frame.revision.notna()
    train_limit=pd.to_datetime((frame.date.dt.year-1).astype(str)+'-06-30')
    cal_limit=pd.to_datetime((frame.date.dt.year-1).astype(str)+'-12-31')
    time_ok=frame.input_date.eq(frame.date-pd.Timedelta(days=1))&frame.train_end.le(train_limit)&frame.train_end.lt(frame.calibration_end)&frame.calibration_end.le(cal_limit)&frame.calibration_end.lt(frame.date)
    bounds=frame.revision_lower.le(frame.revision)&frame.revision.le(frame.revision_upper)
    models=frame.selected_model.isin(['baseline','daily_hgb','momentum_hgb','extended_hgb','extended_hgb_deeper',
                                    'local_ridge','pooled_poisson','late_persistence'])
    if (present&(~time_ok|~bounds|~models|frame.observed.isna()|frame.baseline.isna())).any():
        raise ValueError('보완 추정의 시간 분리·범위·비교 대상을 확인하지 못했습니다.')
    return frame


def load_event_revision(data_root,codes,start,end):
    meta=load_bundle(data_root)
    frame=validate_events(pd.read_csv(ROOT/'event_predictions.csv',dtype={'sgg_code':str},float_precision='round_trip'))
    frame=frame.loc[frame.sgg_code.isin(codes)&frame.date.between(pd.Timestamp(start),pd.Timestamp(end))].copy()
    return frame,dict(meta,selections=[fold for fold in meta['selections'] if fold['region'] in codes and fold['test_year'] in set(frame.date.dt.year)])


def attach_revision(daily,frame=None):
    result=daily.copy(deep=True)
    if frame is None or frame.empty:
        for key in (*PLOT_FIELDS,*SIGNALS.values()):result[key]=np.nan
        for key in META_FIELDS:result[key]=None
        result['revision_status']='unavailable'
        return result
    checked=validate_events(frame)
    columns=['sgg_code','date','observed','baseline','revision','revision_lower','revision_upper',
             'selected_model','input_date','train_end','calibration_end',*SIGNALS]
    rename={'sgg_code':'region','observed':'revision_observed_ref','baseline':'revision_baseline_ref',
        'revision':'pm25_revision','revision_lower':'pm25_revision_lower','revision_upper':'pm25_revision_upper',
        'selected_model':'revision_model','input_date':'revision_input_date','train_end':'revision_train_end',
        'calibration_end':'revision_calibration_end',**SIGNALS}
    result=result.merge(checked[columns].rename(columns=rename),on=['region','date'],how='left',validate='one_to_one')
    present=result.pm25_revision.notna()
    agrees=np.isclose(result.pm25,result.revision_observed_ref,rtol=0,atol=1e-10,equal_nan=False)&np.isclose(result.pm25_prediction,result.revision_baseline_ref,rtol=0,atol=1e-9,equal_nan=False)
    result['revision_status']=np.where(present&agrees,'evaluated',np.where(present,'reference_mismatch','unavailable'))
    result.loc[~agrees,list(PLOT_FIELDS[:3])]=np.nan
    result['revision_error']=result.pm25-result.pm25_revision
    return result


def revision_summary(daily):
    paired=daily.loc[daily[['pm25','pm25_prediction','pm25_revision']].notna().all(axis=1)]
    n=len(paired);before=float((paired.pm25-paired.pm25_prediction).abs().mean()) if n else None
    after=float(paired.revision_error.abs().mean()) if n else None
    return dict(matched_days=n,expected_days=len(daily),old_mae=before,new_mae=after,
        improvement_percent=100*(before-after)/before if n and before else None,
        new_rmse=float(np.sqrt(np.mean(paired.revision_error**2))) if n else None,
        new_bias=float(paired.revision_error.mean()) if n else None,
        interval_coverage=float(paired.pm25.between(paired.pm25_revision_lower,paired.pm25_revision_upper).mean()) if n else None)
