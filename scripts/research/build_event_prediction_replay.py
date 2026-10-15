"""Reproduce pre-target-year background models for the existing event windows.

Writes new reviewed replay outputs only. Never changes research source or model
artifacts and never selects on the policy event or evaluated year outcomes.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from clicomap.data_access.paths import DataPaths, REPOSITORY
from clicomap.data_access.policy_history import load_catalog, CATALOG
from clicomap.data_access.replay_predictions import digest, code_digest, validate_ledger
from clicomap.research_validation.policy_reliability import checked_panel, background_forecast
from clicomap.research_validation.normal_context import features, WEATHER


def model_inputs(panel, model):
    target, base = features(panel[['date','pm25']],panel[['date',*WEATHER]])
    if model == 'persistence':
        return base[['pm_lag_1']]
    if model == 'ridge_original_features':
        return base
    augmented = base.copy()
    augmented['pm_lag_3'] = target.pm25.shift(3)
    augmented['pm_prior_ewm_7'] = target.pm25.shift(1).ewm(span=7,min_periods=7).mean()
    met = panel.set_index('date').reindex(base.index)
    for field in ('u10_ms','v10_ms','dewpoint_temperature_2m_c'):
        if field in met:
            augmented[field+'_lag_1'] = met[field].shift(1)
    for field in ('pblh_m','precipitation_mm'):
        augmented['log_'+field+'_lag_1'] = np.log1p(base[field+'_lag_1'])
    return augmented


def build(data_root, output):
    paths = DataPaths(data_root,output)
    observation, weather = paths.processed/'pm25_sgg_daily.parquet', paths.processed/'weather_sgg_daily.parquet'
    source_paths = (Path(__file__),REPOSITORY/'clicomap/research_validation/policy_reliability.py',
                    REPOSITORY/'clicomap/research_validation/normal_context.py',CATALOG)
    code_before = {p.relative_to(REPOSITORY).as_posix():code_digest(p) for p in source_paths}
    inputs = {key:dict(path=p.relative_to(paths.data_root).as_posix(),sha256=digest(p))
              for key,p in [('observations',observation),('weather',weather)]}
    panel,quality = checked_panel(pd.read_parquet(observation),pd.read_parquet(weather))
    dates = sorted({day for event in load_catalog()['events'] for day in pd.date_range(
        pd.Timestamp(event['date'])-pd.Timedelta(days=7),pd.Timestamp(event['date'])+pd.Timedelta(days=7))})
    rows,folds,exclusions = [],[],[]
    regions = sorted(panel.sgg_code.unique())
    for position,region in enumerate(regions,1):
        local = panel.loc[panel.sgg_code.eq(region)].sort_values('date')
        targets = pd.DataFrame({'date':dates})
        targets = targets.merge(local[['date','pm25']],on='date',how='left',validate='one_to_one')
        for year in sorted({d.year for d in dates}):
            window = targets.loc[targets.date.dt.year.eq(year)].copy()
            window['sgg_code'] = region
            window['prediction_input_date'] = window.date-pd.Timedelta(days=1)
            window['prediction_test_year'] = year
            window['prediction_observed_ref'] = window.pop('pm25')
            for field in ('pm25_prediction','pm25_prediction_lower','pm25_prediction_upper'):
                window[field] = np.nan
            window['prediction_model'] = None
            window['prediction_train_end'] = pd.NaT
            window['prediction_calibration_end'] = pd.NaT
            window['prediction_inputs_imputed'] = pd.Series(pd.NA,index=window.index,dtype='boolean')
            window['prediction_status'] = 'target_or_previous_pm_missing'
            try:
                with threadpool_limits(limits=4):
                    report,metrics,forecast = background_forecast(local,test_year=year)
                selected = report['selection']['model']
                indexed = forecast.set_index('date').reindex(window.date)
                window['pm25_prediction'] = indexed.selected_pretest.to_numpy()
                window['pm25_prediction_lower'] = indexed.selected_pretest_lower.to_numpy()
                window['pm25_prediction_upper'] = indexed.selected_pretest_upper.to_numpy()
                window['prediction_model'] = selected
                window['prediction_train_end'] = pd.Timestamp(year-1,6,30)
                window['prediction_calibration_end'] = pd.Timestamp(year-1,12,31)
                x = model_inputs(local,selected)
                imputed = x.reindex(window.date).isna().any(axis=1).to_numpy()
                window.loc[window.pm25_prediction.notna(),'prediction_inputs_imputed'] = imputed[window.pm25_prediction.notna()]
                window.loc[window.pm25_prediction.notna(),'prediction_status'] = 'evaluated'
                score = metrics.loc[metrics.model.eq('selected_pretest') & metrics.group.eq('all')].iloc[0].to_dict()
                folds.append(dict(region=region,test_year=year,selected=report['selection'],
                    train_end=f'{year-1}-06-30',calibration_end=f'{year-1}-12-31',
                    fit_days=report['fit_days'],selection_days=report['selection_days'],calibration_days=report['calibration_days'],
                    inputs=list(x.columns),year_metrics=score))
            except ValueError as exc:
                if 'Insufficient chronological' not in str(exc):
                    raise
                exclusions.append(dict(region=region,test_year=year,reason=str(exc)))
                window['prediction_status'] = 'insufficient_chronological_history'
            rows.append(window)
        if position%25==0:
            print(f'Chronological event replay {position}/{len(regions)}',flush=True)
    result = validate_ledger(pd.concat(rows,ignore_index=True).sort_values(['sgg_code','date']))
    comparison = compare_previous(result)
    if inputs != {key:dict(path=p.relative_to(paths.data_root).as_posix(),sha256=digest(p))
                   for key,p in [('observations',observation),('weather',weather)]} or code_before != {p.relative_to(REPOSITORY).as_posix():code_digest(p) for p in source_paths}:
        raise ValueError('Source changed during event prediction replay')
    output.mkdir(parents=True,exist_ok=True)
    ledger = output/'predictions.csv'; result.to_csv(ledger,index=False,encoding='utf-8-sig')
    metadata = dict(version=1,label='하루 앞 모델 추정 · 과거 재현',
        method='reviewed regional background_forecast / selected_pretest; yearly chronological train-select-refit-calibrate-test',
        input_description='모형별 전일까지의 PM2.5·기상·달력(일부 이전 3일·7일 이력). 전일 농도 유지 후보가 선택되면 기상은 사용하지 않습니다. 표시 변수 선택은 모델 입력을 바꾸지 않습니다.',
        input_availability_verified=False,production_enabled=False,policy_effect_validated=False,
        interval_nominal_coverage=.9,interval_guarantee=False,inputs=inputs,source_code_sha256=code_before,
        ledger_sha256=digest(ledger),source_code_hash_format='sha256_lf_normalized',quality=quality,folds=folds,exclusions=exclusions,
        rows=len(result),prediction_rows=int(result.pm25_prediction.notna().sum()),
        original_2025_comparison=comparison,
        interpretation='retrospective_time_separated_hindcast_not_historical_issued_forecast_or_causal_policy_effect',
        limitations=['Finalized observations/reanalysis; historical publication availability unverified.',
          'Fixed original study requires at least 90 evaluated dates in the target year; eligibility is retrospective.',
          'Missing predictors may use training medians; missing targets/previous PM are not filled.',
          '2023/2025 outcomes were already studied elsewhere, not claimed as untouched independent tests.',
          'An observed-minus-model residual contains model error and unmeasured causes, not a policy effect.',
          'Nominal 90% past-residual ranges do not guarantee coverage; report empirical coverage on matched dates.'])
    (output/'prediction_sources.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({k:metadata[k] for k in ('rows','prediction_rows','original_2025_comparison')},ensure_ascii=False),flush=True)


def compare_previous(result):
    receipt = REPOSITORY/'data/policy_reliability/2026-10-13/evaluation.json'
    old_path = REPOSITORY/'tmp/planning/policy-reliability-2026-10-13-reviewed/forecast_daily_2025.csv'
    recorded = json.loads(receipt.read_text(encoding='utf-8'))
    if digest(old_path) != recorded['outputs']['forecast_daily_2025.csv']['sha256']:
        raise ValueError('Archived 2025 prediction ledger does not match its receipt')
    old = pd.read_csv(old_path,dtype={'region':str},parse_dates=['date'],float_precision='round_trip')
    expected = result.loc[result.prediction_test_year.eq(2025) & result.pm25_prediction.notna()]
    joined = expected.merge(old,left_on=['sgg_code','date'],right_on=['region','date'],how='left',validate='one_to_one')
    errors = {}
    for now, prior in [('prediction_observed_ref','observed'),('pm25_prediction','selected_pretest'),
                       ('pm25_prediction_lower','selected_pretest_lower'),('pm25_prediction_upper','selected_pretest_upper')]:
        if joined[prior].isna().any():
            raise ValueError('A reproduced 2025 target is absent in the original ledger')
        errors[now] = float((joined[now]-joined[prior]).abs().max())
        if errors[now]>1e-9:
            raise ValueError(f'Reproduced 2025 values differ: {now} {errors[now]}')
    return dict(matched_days=len(joined),max_abs_difference=errors,tolerance=1e-9,
                source_sha256=digest(old_path),receipt_sha256=digest(receipt))


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__)
    parser.add_argument('--data-root',type=Path,default=DataPaths.from_environment().data_root)
    parser.add_argument('--output',type=Path,default=REPOSITORY/'data/event_replay/2026-10-14')
    args=parser.parse_args(); build(args.data_root,args.output)
