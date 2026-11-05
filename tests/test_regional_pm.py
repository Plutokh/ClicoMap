import numpy as np
import pandas as pd
import pytest

from clicomap.research_validation.regional_pm import (
    alerts, calibrated, decision_frontier, masks, scores, target_quantiles, validate_pairs,
)


def sample():
    return pd.DataFrame(dict(
        date=pd.date_range('2025-01-01', periods=4), observed=[40., 20., 40., 20.],
        previous=[20., 40., 40., 20.], predicted=[30., 40., 40., 10.],
        lower=[10., 10., 10., 0.], upper=[45., 50., 50., 30.],
        training_p80=[30.] * 4,
    ))


def test_alerts_measure_misses_and_false_alarms_without_probabilities():
    frame = sample()
    point, upper = alerts(frame, 'point_gt35'), alerts(frame, 'upper_gt35')
    assert [point[x] for x in ['tp', 'fn', 'fp', 'tn']] == [1, 1, 1, 1]
    assert point['onset_n'] == 1 and point['onset_misses'] == 1
    assert point['precision'] == point['recall'] == point['false_positive_rate'] == .5
    assert [upper[x] for x in ['tp', 'fn', 'fp', 'tn']] == [2, 0, 1, 1]
    assert upper['onset_misses'] == 0 and upper['precision'] == 2 / 3
    assert point['high_dates'] == 2 and upper['onset_dates'] == 1
    assert 'probability' not in upper


def test_exact_35_is_not_an_event_and_no_events_is_not_perfect_recall():
    frame = sample().assign(observed=35., predicted=35., upper=35.)
    result = alerts(frame, 'upper_gt35')
    assert result['tp'] == result['fn'] == result['fp'] == 0 and result['tn'] == 4
    assert result['recall'] is None and result['precision'] is None
    assert not masks(frame)['high35'].any()
    assert scores(frame.loc[masks(frame)['high35']])['mae'] is None


def test_decision_sensitivity_preserves_ties_and_cost_ratio_is_explicit():
    rows = [dict(model='a', rule='point_gt35', fp=0, fn=2),
            dict(model='b', rule='upper_gt35', fp=10, fn=0)]
    frontier = decision_frontier(rows)
    assert frontier[0]['tied_options'] == [dict(model='a', rule='point_gt35')]
    assert len(frontier[1]['tied_options']) == 2
    assert frontier[-1]['minimum_loss'] == 10
    assert frontier[-1]['tied_options'] == [dict(model='b', rule='upper_gt35')]


def test_cqr_uses_only_old_calibration_and_repairs_crossing():
    dates = list(pd.date_range('2024-07-01', periods=60)) + [pd.Timestamp('2025-01-01')]
    raw = pd.DataFrame(dict(region='r', date=dates, model='m', horizon=2,
        split=['calibration'] * 60 + ['evaluation'], observed=[10.] * 60 + [100.],
        q05=5., q50=3., q95=7.))
    ledger, adjustment = calibrated(raw)
    assert adjustment == [dict(region='r', model='m', horizon=2, n=60, padding=3.)]
    assert ledger.iloc[0].lower == 0 and ledger.iloc[0].upper == 10
    assert ledger.iloc[0].predicted == 3
    other, _ = calibrated(raw.assign(observed=[10.] * 60 + [1000.]))
    assert other.iloc[0].upper == ledger.iloc[0].upper
    with pytest.raises(ValueError, match='periods'):
        calibrated(raw.assign(date=[pd.Timestamp('2025-01-02')] + dates[1:]))
    with pytest.raises(ValueError, match='duplicated'):
        calibrated(pd.concat([raw, raw.iloc[[0]]]))


def test_target_step_two_is_not_step_one_and_native_negative_is_preserved():
    q = np.array([[[[-1., 1., 3.], [10., 20., 30.]]]])
    np.testing.assert_array_equal(target_quantiles(q, [.05, .5, .95], 2), [[10., 20., 30.]])
    np.testing.assert_array_equal(target_quantiles(q[:, :, :1], [.05, .5, .95], 1), [[-1., 1., 3.]])
    with pytest.raises(ValueError):
        target_quantiles(q, [.05, .5, .95], 1)
    with pytest.raises(ValueError):
        target_quantiles(q, [.05, .5, .5], 2)


def test_pairs_cannot_change_labels_between_methods_or_horizons():
    base = sample().assign(region='r', period='2025')
    ledger = pd.concat([base.assign(model=m, horizon=h) for h in [1, 2] for m in ['a', 'b']]
                       + [base.assign(model='selected_weather', horizon=1)], ignore_index=True)
    validate_pairs(ledger, ['a', 'b'])
    changed = ledger.copy()
    changed.loc[changed.index[-1], 'observed'] = 100.
    with pytest.raises(ValueError, match='paired targets'):
        validate_pairs(changed, ['a', 'b'])
    with pytest.raises(ValueError, match='Missing/unexpected'):
        validate_pairs(ledger.loc[ledger.model.ne('selected_weather')], ['a', 'b'])


def test_scores_use_scalar_interval_penalty():
    frame = sample()
    metric = scores(frame)
    assert metric['mae'] == 10 and metric['bias'] == 0
    assert metric['coverage'] == 1 and metric['hits'] == 4
    assert metric['interval_score'] == 36.25
    high = frame.loc[masks(frame)['onset35']]
    assert len(high) == 1 and high.iloc[0].date == pd.Timestamp('2025-01-01')
