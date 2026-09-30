"""Selection leakage, paired cohorts, denominator and grouped sensitivity checks."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.extension import (
    BASE, coverage, diagnostics, lock_selection, paired_rows, pair_metrics,
    validate_predictions, validate_protocol)
from clicomap.research_validation.operation_models import MODELS, MODES


def protocol():
    return json.loads((Path(__file__).parents[1]/'data/case_validation/extension_protocol.json').read_bytes())


def predictions(months=('2020-01', '2023-12', '2024-01', '2025-01', '2025-02')):
    rows = []
    for month in months:
        for unit in ['1호기', '2호기']:
            for pollutant in ['NOx', 'SOx']:
                for mode in MODES:
                    for i, model in enumerate(MODELS):
                        rows.append(dict(plant_id='taean', unit_id=unit, month=month,
                            pollutant=pollutant, mode=mode, model=model, observed_t=10.,
                            predicted_t=12. if model == BASE else 10.+i/10,
                            observed_generation_mwh=100., input_generation_mwh=95.,
                            observed_load_group='low_monthly_average',
                            mass_training_end=str(pd.Period(month, freq='M')-4),
                            annual_assumed_available_from=str(pd.Period(month, freq='M')-12),
                            annual_feature_age_months=18))
    return pd.DataFrame(rows)


def test_selection_ignores_later_scores_even_with_wrong_phase_labels():
    x = predictions().assign(phase='development')
    before, _ = lock_selection(x, protocol())
    x.loc[x.month.ge('2024-01') & x.model.eq('operation_intensity'), 'predicted_t'] = 1e9
    after, _ = lock_selection(x, protocol())
    assert before == after
    assert {c['model'] for c in before} == {'operation_intensity'}
    assert {c['development_observations'] for c in before} == {4}


def test_baseline_wins_exact_selection_tie_and_protocol_cannot_drift():
    x = predictions()
    x['predicted_t'] = 11.
    choices, _ = lock_selection(x, protocol())
    assert all(c['model'] == BASE for c in choices)
    with pytest.raises(ValueError, match='protocol'):
        validate_protocol({**protocol(), 'selection_period': '2020-01/2025-06'})


@pytest.mark.parametrize('defect', ['duplicate', 'missing_model', 'target_mismatch', 'future_mass', 'future_annual', 'infinite'])
def test_invalid_evidence_cannot_silently_score(defect):
    x = predictions()
    if defect == 'duplicate': x = pd.concat([x, x.iloc[[0]]])
    elif defect == 'missing_model': x = x.iloc[1:]
    elif defect == 'target_mismatch': x.loc[0, 'observed_t'] = 13.
    elif defect == 'future_mass': x.loc[0, 'mass_training_end'] = '2020-01'
    elif defect == 'future_annual': x.loc[0, 'annual_assumed_available_from'] = '2020-02'
    elif defect == 'infinite': x.loc[0, 'predicted_t'] = np.inf
    with pytest.raises(ValueError): validate_predictions(x)


def test_paired_metrics_equal_weight_units_and_preserve_wape_denominator():
    x = pd.DataFrame(dict(plant_id=['taean']*3, unit_id=['1호기','1호기','2호기'],
        month=['2025-01','2025-02','2025-01'], observed_t=[10.,10.,100.],
        baseline_t=[12.,14.,110.], candidate_t=[11.,11.,98.]))
    actual = pair_metrics(x)
    # Unit MAEs 3 and 10 get equal weights, despite unequal row counts.
    assert actual['baseline_mae_t'] == 6.5
    assert actual['candidate_mae_t'] == 1.5
    assert actual['baseline_wape_pct'] == pytest.approx(100*16/120)
    assert actual['candidate_bias_t'] == -.5


def test_sensitivity_removes_whole_units_and_months_without_reselection():
    x = predictions()
    choices, _ = lock_selection(x, protocol())
    pairs = paired_rows(x[x.month.ge('2025-01')], choices)
    compared, sensitivity = diagnostics(pairs)
    assert compared.observations.eq(4).all()
    assert compared.units.eq(2).all()
    assert len(sensitivity) == 16
    assert sensitivity[sensitivity.omitted_dimension.eq('month')].calendar_months.eq(1).all()
    assert sensitivity[sensitivity.omitted_dimension.eq('unit_id')].units.eq(1).all()
    assert sensitivity.selected_model.eq('operation_intensity').all()
    assert not compared.auto_promote.any() and not compared.policy_effect_validated.any()


def test_coverage_counts_unique_targets_and_requires_exclusions():
    x = predictions(('2025-01',))
    keys = ['plant_id','unit_id','month','pollutant']
    expected = pd.MultiIndex.from_product([['taean'], [f'{i}호기' for i in range(1,11)],
        pd.period_range('2025-01','2025-06',freq='M').astype(str), ['NOx','SOx']], names=keys).to_frame(index=False)
    rejected = expected.merge(x[keys].drop_duplicates(), on=keys, how='left', indicator=True)
    rejected = rejected[rejected['_merge'].eq('left_only')][keys].assign(reason='missing_target_record')
    result = coverage(x, rejected, protocol())
    assert len(result) == 120 and result.status.eq('evaluated').sum() == 4
    with pytest.raises(ValueError, match='Every target'):
        coverage(x, rejected.iloc[1:], protocol())
    with pytest.raises(ValueError, match='Overlapping'):
        coverage(x, pd.concat([rejected, x[keys].iloc[[0]].assign(reason='invalid')]), protocol())
