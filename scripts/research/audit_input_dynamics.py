"""Reproducible regional input/lag audit; never writes original research inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pandas as pd
from threadpoolctl import threadpool_limits
from clicomap.data_access.paths import DataPaths
from clicomap.research_validation.policy_reliability import checked_panel
from clicomap.research_validation.input_dynamics import (
    VERSION, FIELDS, BLOCKS, ALPHAS, calendar_panel, associations,
    conditional_pm_coefficients, multivariate_hindcast)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--regions', nargs='+')
    args = parser.parse_args()
    paths = DataPaths.from_environment()
    if args.output.resolve().is_relative_to(paths.data_root):
        raise ValueError('Output must remain outside raw/processed model inputs')
    args.output.mkdir(parents=True, exist_ok=True)
    sources = [paths.processed/'pm25_sgg_daily.parquet', paths.processed/'weather_sgg_daily.parquet']
    code = [Path(__file__).resolve(), ROOT/'clicomap/research_validation/input_dynamics.py',
            ROOT/'clicomap/research_validation/policy_reliability.py', ROOT/'clicomap/research_validation/normal_context.py',
            ROOT/'clicomap/data_access/policy_history.py']
    before = {str(p.relative_to(ROOT)): digest(p) for p in sources + code}
    panel, quality = checked_panel(*(pd.read_parquet(p) for p in sources))
    regions = sorted(args.regions or panel.sgg_code.unique())
    if set(regions) - set(panel.sgg_code):
        raise ValueError('Unknown region requested')
    outputs = {name: [] for name in ['associations', 'conditional_pm', 'hindcast_metrics', 'selection', 'pm_predictions', 'joint_response']}
    profiles, failures = [], []
    for i, region in enumerate(regions):
        try:
            local = calendar_panel(panel.loc[panel.sgg_code.eq(region)])
            profiles.append(dict(region=region, start=str(local.index.min().date()), end=str(local.index.max().date()),
                calendar_days=len(local), **{f + '_valid': int(local[f].notna().sum()) for f in local}))
            outputs['associations'].append(associations(local).assign(region=region))
            for bandwidth in (7, 14, 28):
                outputs['conditional_pm'].append(conditional_pm_coefficients(local, hac_days=bandwidth).assign(region=region))
            for year in (2024, 2025):
                scores, selection, daily, response = multivariate_hindcast(local, year)
                for name, result in zip(['hindcast_metrics', 'selection', 'pm_predictions', 'joint_response'],
                                        [scores, selection, daily, response]):
                    outputs[name].append(result.assign(region=region))
        except ValueError as exc:
            failures.append(dict(region=region, reason=str(exc)))
        if (i + 1) % 10 == 0 or i + 1 == len(regions):
            print(f'Input dynamics audited {i+1}/{len(regions)} regions', flush=True)
    tables = {name: pd.concat(frames, ignore_index=True) for name, frames in outputs.items() if frames}
    if 'hindcast_metrics' not in tables:
        raise ValueError('No supported models')
    files = {}
    for name, frame in tables.items():
        path = args.output/(name + '.parquet')
        frame.to_parquet(path, index=False)
        files[path.name] = dict(rows=len(frame), sha256=digest(path))
    pd.DataFrame(profiles).to_csv(args.output/'quality_by_region.csv', index=False, encoding='utf-8-sig')
    m = tables['hindcast_metrics']
    summaries = []
    for year in (2024, 2025):
        pm = m.loc[m.test_year.eq(year) & m.target.eq('pm25')]
        pivot = pm.pivot(index='region', columns='model', values='mae')
        summaries.append(dict(test_year=year, regions=len(pivot),
            equal_region_mae={c: float(pivot[c].mean()) for c in pivot},
            selected_beats_own_count=int(pivot.selected_pretest.lt(pivot.own_history).sum()),
            distributed_beats_own_count=int(pivot.distributed.lt(pivot.own_history).sum()),
            selected_beats_persistence_count=int(pivot.selected_pretest.lt(pivot.persistence).sum()),
            median_selected_coverage=float(pm.loc[pm.model.eq('selected_pretest'), 'coverage'].median())))
    report = dict(version=VERSION, reviewed_on='2026-10-14', quality=quality, requested_regions=len(regions),
        successful_regions=len(profiles), failures=failures, summaries=summaries,
        fields=FIELDS, lag_days=7, lag_blocks=BLOCKS, alpha_candidates=ALPHAS,
        coefficient_fit_end='2023-12-31', calendar_adjustment_fit_end='2023-12-31',
        hac_bandwidth_days=[7, 14, 28], source_code_sha256=before,
        sources_and_code_unchanged=before == {str(p.relative_to(ROOT)):digest(p) for p in sources + code},
        outputs=files, production_enabled=False, causal_effect_validated=False,
        references=[
            'https://pmc.ncbi.nlm.nih.gov/articles/PMC2998707/',
            'https://www.statsmodels.org/stable/vector_ar.html',
            'https://www.statsmodels.org/dev/generated/statsmodels.stats.sandwich_covariance.cov_hac.html',
            'https://sklearn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html',
            'https://acp.copernicus.org/articles/18/15125/2018/acp-18-15125-2018.html'],
        limitations=[
            'Correlations/conditional coefficients are predictive associations, not causal effects or physical source fractions.',
            'Positive lag means predictor(t-lag) compared with target(t); all ordered input pairs are included, not only PM.',
            'Raw correlations include seasonality; Fourier/trend/weekday residual and daily-difference diagnostics are also supplied. Neither adjustment guarantees stationarity or no confounding.',
            'Pointwise normal HAC intervals (7/14/28 actual calendar days) are exploratory, not simultaneous intervals or multiple-testing-adjusted significance.',
            'Lag blocks 1,2,3-4,5-7 and alpha grid are declared analysis choices, not published Korean physical constants. Block means require every day valid.',
            'One input unit on every included past day, holding others fixed, may be physically implausible for correlated weather. Joint coefficients are not structural impulse responses.',
            'For test year Y: fit through Y-3, choose on Y-2, refit through Y-2, calibrate on Y-1, test on Y. All candidates use identical complete seven-day samples.',
            'Finalized observations and reanalysis availability at historical issue time is unverified: retrospective one-day hindcast, not deployable forecast.',
            '2024/2025 were already explored by other project audits; these are chronological benchmark folds, not a newly untouched prospective test.',
            'Median region MAE summaries are not station/population-weighted. Spatial dependence prevents interpreting 250 regions as independent replications.',
            'No daily policy implementation intensity, foreign transport, dust, chemistry or humidity observations; dewpoint is not relative humidity. No PM-to-weather causal claim.',
            '90% residual intervals have measured coverage only; serial dependence and drift prevent a coverage guarantee. Missing rows excluded, never zero-filled.',
        ])
    (args.output/'evaluation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    print(json.dumps(dict(summaries=summaries, failures=failures), ensure_ascii=False), flush=True)


if __name__ == '__main__':
    # Small regional linear systems are faster and reproducible without nested
    # 18-thread BLAS pools. This scoped limit does not change the user's runtime.
    with threadpool_limits(limits=1):
        main()
