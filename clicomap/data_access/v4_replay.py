"""Verified v4 matched-condition replay, independent of legacy day-ahead ledgers."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest,comparison_summary
from .replay_revision import revision_summary
ROOT=REPOSITORY/'data/pm_v4_revision/2026-10-15'


def revisions(data_root):
    from clicomap.utils.file_revision import file_revision
    paths=[ROOT/'evaluation.json',ROOT/'diagnostics/manifest.json']
    try:
        meta=json.loads(paths[0].read_text(encoding='utf-8'))
        paths += [ROOT/name for name in meta['outputs']]
        paths += [REPOSITORY/name for name in meta['source_code_sha256']]
        paths += [REPOSITORY/name for name in meta.get('producing_source_archives',{}).values()]
        paths += [Path(data_root)/item['path'] for item in meta['point_stage']['input_hashes'].values()]
        diag=json.loads((ROOT/'diagnostics/manifest.json').read_text(encoding='utf-8'))
        paths += [ROOT/'diagnostics'/name for name in diag['outputs']]
        paths += [REPOSITORY/name for name in diag['source_code_sha256']]
    except (OSError,ValueError,KeyError):pass
    return tuple(file_revision(path) for path in paths)


def load_bundle(data_root):
    meta=json.loads((ROOT/'evaluation.json').read_text(encoding='utf-8'))
    if meta['version']!='pm_v4_revision_v1' or meta['production_enabled'] is not False or meta['policy_effect_validated'] is not False:
        raise ValueError('v4 보완 평가 범위를 확인하세요.')
    for name,item in meta['outputs'].items():
        if Path(name).name!=name or digest(ROOT/name)!=item['sha256']:raise ValueError('v4 결과 출처가 다릅니다.')
    for name,value in meta['source_code_sha256'].items():
        record=meta.get('producing_source_archives',{}).get(name,name)
        if code_digest(REPOSITORY/record)!=value:raise ValueError('v4 분석 코드가 출처와 다릅니다.')
    for item in meta['point_stage']['input_hashes'].values():
        if digest(Path(data_root)/item['path'])!=item['sha256']:raise ValueError('v4 입력이 출처와 다릅니다.')
    return meta


def load_diagnostics():
    folder=ROOT/'diagnostics';meta=json.loads((folder/'manifest.json').read_text(encoding='utf-8'))
    if meta['prediction_ledger_sha256']!=digest(ROOT/'predictions.parquet'):raise ValueError('오차 진단의 비교 원장이 다릅니다.')
    for name,value in meta['outputs'].items():
        if Path(name).name!=name or digest(folder/name)!=value:raise ValueError('오차 진단 결과 출처가 다릅니다.')
    for name,value in meta['source_code_sha256'].items():
        if code_digest(REPOSITORY/name)!=value:raise ValueError('오차 진단 코드 출처가 다릅니다.')
    return pd.read_csv(folder/'error_signals.csv'),pd.read_csv(folder/'paired_uncertainty.csv'),meta


def validate(frame):
    if frame.duplicated(['sgg_code','date']).any():raise ValueError('v4 지역·날짜 중복')
    if not frame.train_end.lt(frame.date).all():raise ValueError('v4 학습 시점 오류')
    for point in ['v4','revision']:
        if not frame[point+'_calibration_end'].lt(frame.date).all():raise ValueError('v4 잔차 보정 시점 오류')
        lo,hi=frame[point+'_context_lower'],frame[point+'_context_upper']
        if not np.isfinite(frame[[point,point+'_context_lower',point+'_context_upper']]).all().all() or (lo<0).any() or (lo>hi).any():raise ValueError('v4 추정·범위 오류')
    return frame


def load_window(data_root,codes,start,end):
    meta=load_bundle(data_root)
    frame=pd.read_parquet(ROOT/'predictions.parquet',filters=[('sgg_code','in',codes),('date','>=',pd.Timestamp(start)),('date','<=',pd.Timestamp(end))])
    return validate(frame),meta


def attach(daily,frame,meta):
    """Only replace legacy estimates when the exact current observed target agrees."""
    result=daily.copy(deep=True)
    columns=['pm25_prediction','pm25_prediction_lower','pm25_prediction_upper','prediction_observed_ref','prediction_error',
        'pm25_revision','pm25_revision_lower','pm25_revision_upper','revision_error',
        'prediction_input_date','prediction_train_end','prediction_calibration_end','prediction_model','prediction_test_year','prediction_inputs_imputed','prediction_status',
        'revision_input_date','revision_train_end','revision_calibration_end','revision_model','revision_status']
    result=result.drop(columns=[c for c in columns if c in result])
    selected_base='v4' if meta['selected_point']=='v4' else 'revision'
    q=validate(frame).copy();q['region']=q.sgg_code
    mapping={'v4':'pm25_prediction','v4_static_lower':'pm25_prediction_lower','v4_static_upper':'pm25_prediction_upper',
        'pm25':'prediction_observed_ref','selected':'pm25_revision',selected_base+'_context_lower':'pm25_revision_lower',selected_base+'_context_upper':'pm25_revision_upper',
        'train_end':'prediction_train_end'}
    q['prediction_calibration_end']=q['v4_calibration_end']
    q['revision_calibration_end']=q[selected_base+'_calibration_end']
    q=q.rename(columns=mapping)
    needed=['region','date',*mapping.values(),'prediction_calibration_end','revision_calibration_end']
    result=result.merge(q[list(dict.fromkeys(needed))],on=['region','date'],how='left',validate='one_to_one')
    agrees=np.isclose(result.pm25,result.prediction_observed_ref,rtol=0,atol=1e-10,equal_nan=False)
    for c in ['pm25_prediction','pm25_prediction_lower','pm25_prediction_upper','pm25_revision','pm25_revision_lower','pm25_revision_upper']:
        result.loc[~agrees,c]=np.nan
    result['prediction_error']=result.pm25-result.pm25_prediction;result['revision_error']=result.pm25-result.pm25_revision
    result['prediction_input_date']=result.date;result['revision_input_date']=result.date
    result['revision_train_end']=result.prediction_train_end
    result['prediction_model']='archived_v4';result['revision_model']=meta['point_stage']['selected']
    result['prediction_test_year']=result.date.dt.year;result['prediction_inputs_imputed']=False
    result['prediction_status']=np.where(agrees,'evaluated','observed_reference_mismatch')
    result['revision_status']=result.prediction_status
    return result
