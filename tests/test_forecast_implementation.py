import numpy as np
import pandas as pd
import pytest

from clicomap.data_access.forecast_implementation import TERMS, load_traces, trace_for
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook


def test_every_archived_outlook_has_a_reproducible_center_and_upper():
    paths = DataPaths.from_environment()
    forecast, _, evaluation = load_outlook(paths)
    traces = load_traces(paths, evaluation['files'], evaluation['inputs']['selection_sha256'])
    facts = traces.rows
    archive = forecast.set_index(['region', 'date']).sort_index()
    pd.testing.assert_index_equal(facts.index, archive.index)
    np.testing.assert_allclose(facts[list(TERMS)].sum(axis=1), archive.center, rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(facts.filter(like='contributions.').sum(axis=1)+facts.intercept+facts.floor,
                               archive.center, rtol=1e-9, atol=1e-9)
    np.testing.assert_allclose(facts.center+facts.upper_increment, archive.hybrid_upper, rtol=1e-9, atol=1e-9)
    for region, model in traces.ridge.items():
        district_facts = facts.loc[region]
        for name, params in model['features'].items():
            used = district_facts['features.'+name].fillna(params['median'])
            stored = district_facts['filled_features.'+name] if 'filled_features.'+name in district_facts else None
            if stored is not None:
                assert stored.notna().equals(district_facts['features.'+name].isna())
                np.testing.assert_allclose(stored.dropna(), params['median'], rtol=1e-9, atol=1e-9)
            np.testing.assert_allclose((used-params['mean'])/params['scale']*params['coefficient'],
                                       district_facts['contributions.'+name], rtol=1e-9, atol=1e-9)

    district, day = '11680', '2026-05-01'
    row = archive.loc[(district, day)]
    trace = trace_for(traces, district, day, center=row.center, upper=row.hybrid_upper)
    assert trace['method'] == 'ridge_augmented'
    assert trace['features']['pm_lag_1'] == row.previous
    assert len(trace['contributions']) == len(trace['features']) > 10
    values = trace['standardization']['pm_lag_1']
    assert values['used'] == row.previous
    assert values['z']*values['coefficient'] == pytest.approx(trace['contributions']['pm_lag_1'])
    with pytest.raises(ValueError, match='중심 예측값'):
        trace_for(traces, district, day, center=row.center+1, upper=row.hybrid_upper)
    with pytest.raises(ValueError, match='선택이 일치하지'):
        load_traces(paths, evaluation['files'], 'wrong-selection')
