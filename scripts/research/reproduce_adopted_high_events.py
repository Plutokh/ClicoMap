"""Trace archived point forecasts on the worst high-PM2.5 miss dates outside Seoul."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.reporting.outlook_events import PERIODS, busiest, event_days, group_events, outside_seoul
from clicomap.reporting.outlook_validation import holdout_rows
from clicomap.research_validation.normal_context import WEATHER, features
from clicomap.research_validation.policy_reliability import Ridge, checked_panel
from scripts.research.compare_timestral_pm25 import ARCHIVE, verify


def read_panel(regions, observations, fingerprints):
    def verified_table(name):
        path = ROOT/name
        verify(path, fingerprints[name])
        table = (pd.read_parquet(path) if path.suffix == '.parquet'
                 else pd.read_csv(path, dtype={'sgg_code': str}, parse_dates=['date']))
        return table.loc[table.sgg_code.isin(regions)]

    pm = verified_table('clicomap/data/processed/pm25_sgg_daily.parquet')
    weather = [verified_table(name) for name in fingerprints
               if Path(name).name.startswith(('weather_sgg_daily', 'era5_sgg_daily_kst'))]
    if len(weather) != 3:
        raise ValueError('Expected historical, winter and spring weather inputs')
    recent = observations.loc[observations.region.isin(regions) & observations.date.ge('2026-01-01')]
    recent = recent.rename(columns={'region': 'sgg_code'}).assign(
        quality_flag='observed', is_real=recent.pm25.notna(), is_interpolated=False, timezone='Asia/Seoul')
    return checked_panel(pd.concat([pm, recent], ignore_index=True), pd.concat(weather, ignore_index=True))[0]


def trace_region(panel, choice, archived, days, *, fit_parameters=None):
    table = panel.sort_values('date')
    target, x = features(table[['date', 'pm25']], table[['date', *WEATHER]])
    previous = x.pm_lag_1
    fitting = target.pm25.notna() & previous.notna() & (x.index < '2024-07-01')
    method = choice['model']
    if method == 'persistence':
        center = previous
        terms = pd.DataFrame({'prior_pm': previous.loc[days]}, index=days)
        raw = pd.DataFrame({'pm_lag_1': previous.loc[days]}, index=days)
        for key in ('intercept', 'calendar', 'weather', 'floor'):
            terms[key] = 0.
        used = raw.copy()
        partial = raw.copy()
    else:
        if method == 'ridge_augmented':
            x['pm_lag_3'] = target.pm25.shift(3)
            x['pm_prior_ewm_7'] = previous.ewm(span=7, min_periods=7).mean()
            met = table.set_index('date').reindex(x.index)
            for key in ('u10_ms', 'v10_ms', 'dewpoint_temperature_2m_c'):
                x[key+'_lag_1'] = met[key].shift(1)
            for key in ('pblh_m', 'precipitation_mm'):
                x['log_'+key+'_lag_1'] = np.log1p(x[key+'_lag_1'])
        elif method != 'ridge_original_features':
            raise ValueError(f'Unknown archived choice: {method}')
        model = Ridge.fit(x.loc[fitting], target.pm25.loc[fitting], choice['alpha'])
        if fit_parameters is not None:
            fit_parameters.update({
                name: dict(median=float(model.median[name]), mean=float(mean), scale=float(scale), coefficient=float(weight))
                for name, mean, scale, weight in zip(model.columns, model.mean, model.scale, model.coefficient[1:])
            })
        center = pd.Series(np.maximum(0., model.predict(x)), index=x.index)
        raw = x.loc[days]
        used = raw.fillna(model.median)
        partial = model.contributions(raw)
        prior = partial.columns.str.startswith('pm_')
        calendar = partial.columns.str.startswith('season_') | (partial.columns == 'weekend')
        terms = pd.DataFrame({'intercept': model.coefficient[0], 'prior_pm': partial.loc[:, prior].sum(axis=1),
                              'calendar': partial.loc[:, calendar].sum(axis=1),
                              'weather': partial.loc[:, ~(prior | calendar)].sum(axis=1)})
        terms['floor'] = (-terms.sum(axis=1)).clip(lower=0)
    np.testing.assert_allclose(center.loc[archived.index], archived.center, atol=1e-9, rtol=1e-9)
    np.testing.assert_allclose(terms.sum(axis=1), archived.loc[days, 'center'], atol=1e-9, rtol=1e-9)
    chosen = archived.loc[days]
    np.testing.assert_allclose(chosen.center+chosen.q95-chosen.q50, chosen.hybrid_upper, atol=1e-9, rtol=1e-9)
    for day in days:
        yield dict(date=day.date().isoformat(), method=method, **terms.loc[day].to_dict(),
                   center=float(chosen.loc[day, 'center']), upper_increment=float(chosen.loc[day, 'hybrid_upper']-chosen.loc[day, 'center']),
                   features={key: float(value) if pd.notna(value) else None for key, value in raw.loc[day].items()},
                   contributions={key: float(value) for key, value in partial.loc[day].items()},
                   filled_features={key: float(used.at[day, key]) for key in raw.columns[raw.loc[day].isna()]})


def build():
    forecasts, observations, evaluation = load_outlook(DataPaths.from_environment())
    holdout = holdout_rows(forecasts, evaluation['protocol'])
    rows = outside_seoul(holdout)
    severe = []
    for period in PERIODS:
        date = busiest(event_days(rows, period))
        day = rows.loc[rows.date.eq(date)]
        province = busiest(group_events(day, 'province'))
        severe.append(day.loc[day.province.eq(province) & day.paired, ['date', 'region']])
    keys = pd.concat(severe, ignore_index=True)
    regions = keys.region.unique()
    panel = read_panel(regions, observations, evaluation['inputs']['source_sha256'])
    path = ARCHIVE/'model_selection.json'
    verify(path, evaluation['inputs']['selection_sha256'])
    choices = {record['region']: record['selection'] for record in json.loads(path.read_text(encoding='utf-8'))}
    ledger = holdout.set_index(['region', 'date']).sort_index()
    traces = []
    checked = 0
    for region, selected in keys.groupby('region', sort=True):
        history = ledger.loc[region]
        selected_panel = panel.loc[panel.sgg_code.eq(region)]
        traces.extend(dict(region=region, **trace) for trace in trace_region(
            selected_panel, choices[region], history, pd.DatetimeIndex(selected.date)))
        checked += len(history)
    return {'forecast_ledger_sha256': evaluation['files']['forecast_days.parquet'],
            'observation_ledger_sha256': evaluation['files']['observations.parquet'],
            'archived_point_rows_reproduced': checked, 'traces': traces}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    output = parser.parse_args().output
    result = build()
    output.write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf-8')
    print(f'{len(result["traces"])} district-day traces, {result["archived_point_rows_reproduced"]} archived points verified')
