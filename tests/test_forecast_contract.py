import hashlib

import numpy as np
import pandas as pd
import pytest

from clicomap.pipeline import forecast_contract as fc
from clicomap.pipeline.issue_time_features import cutoff_state


def test_issue_times_preserve_leap_day_and_year_boundary():
    t = fc.issue_times('2024-03-01')
    assert str(t['issue_at']) == '2024-02-29 21:00:00+09:00'
    assert str(t['observation_cutoff']) == '2024-02-29 20:00:00+09:00'
    assert str(fc.issue_times('2025-01-01')['target_end']) == '2025-01-02 00:00:00+09:00'
    for invalid in ['2025-01-01T01:00', '2025-01-01T00:00Z', None]:
        with pytest.raises(ValueError):
            fc.issue_times(invalid)


def snapshot(tmp_path):
    p = tmp_path / 'receipt.json'
    p.write_text('test-only provider receipt', encoding='utf-8')
    return pd.DataFrame([dict(feature='forecast_temperature', value=4., source_kind='forecast',
        source_version='provider-v1', source_sha256='a' * 64,
        available_at='2024-02-29T19:00:00+09:00', availability_kind='original_receipt',
        evidence_file=p.name, evidence_sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
        valid_start='2024-03-01T00:00:00+09:00', valid_end='2024-03-02T00:00:00+09:00',
        initialized_at='2024-02-29T00:00:00Z', lineage_verified=True)])


def check(frame, tmp_path):
    return fc.validate_snapshot(frame, '2024-03-01', ['forecast_temperature'], tmp_path)


def test_forecast_valid_after_issue_is_allowed_when_available_before_issue(tmp_path):
    assert check(snapshot(tmp_path), tmp_path)['accepted']


@pytest.mark.parametrize('column,value,reason', [
    ('available_at', '2024-02-29T22:00:00+09:00', 'available_after_issue'),
    ('availability_kind', 'nominal_schedule', 'availability_not_observed'),
    ('available_at', '2024-02-29T19:00:00', 'invalid_or_timezone_free_timestamp'),
    ('source_kind', 'reanalysis', 'disallowed_source_kind'),
    ('source_kind', 'hindcast', 'disallowed_source_kind'),
    ('lineage_verified', False, 'upstream_lineage_unverified'),
    ('initialized_at', '2024-02-29T20:00:00+09:00', 'invalid_forecast_origin'),
    ('valid_end', '2024-03-01T23:00:00+09:00', 'forecast_does_not_cover_target'),
    ('evidence_file', '../outside.json', 'invalid_availability_evidence'),
    ('evidence_sha256', 'b' * 64, 'invalid_availability_evidence'),
    ('value', np.nan, 'missing_or_nonfinite_value'),
    ('source_sha256', '', 'missing_source_hash'),
])
def test_snapshot_rejections(tmp_path, column, value, reason):
    frame = snapshot(tmp_path)
    frame.loc[0, column] = value
    report = check(frame, tmp_path)
    assert not report['accepted']
    assert reason in report['features'][0]['reasons']


def test_observation_cannot_hide_future_quality_window(tmp_path):
    frame = snapshot(tmp_path)
    frame.loc[0, 'source_kind'] = 'observation'
    frame.loc[0, 'valid_start'] = '2024-02-29T01:00:00+09:00'
    frame.loc[0, 'valid_end'] = '2024-03-01T00:00:00+09:00'
    assert 'observation_or_quality_window_too_late' in check(frame, tmp_path)['features'][0]['reasons']
    frame.loc[0, 'valid_end'] = '2024-02-29T18:00:00+09:00'
    assert check(frame, tmp_path)['accepted']


def test_feature_allowlist_and_duplicates(tmp_path):
    frame = snapshot(tmp_path)
    for bad in [pd.concat([frame, frame]), frame.assign(feature='pm25')]:
        with pytest.raises(ValueError, match='exactly one'):
            check(bad, tmp_path)


class Mapper:
    def resolve(self, area, address, station):
        return '11110' if area == 'known' else None


def hourly():
    return pd.DataFrame({'지역': 'known', '망': '도시대기', '측정소코드': 111123,
        '측정일시': [f'20240229{h:02d}' for h in range(1, 25)], 'PM25': np.arange(1, 25.),
        '주소': 'test', 'NO2': .01, 'CO': .3, 'O3': .02})


def test_post_cutoff_pollution_and_mapping_cannot_change_features():
    raw = hourly()
    original = cutoff_state(raw, Mapper())
    raw.loc[20:, ['PM25', 'NO2', 'CO', 'O3']] = 99999
    raw.loc[20:, '지역'] = 'unknown future mapping'
    pd.testing.assert_frame_equal(original, cutoff_state(raw, Mapper()))
    assert original.pm_mean_01_20.iloc[0] == 10.5
    assert original.pm_mean_15_20.iloc[0] == 17.5
    assert original.date.iloc[0] == pd.Timestamp('2024-03-01')
    assert not original.availability_verified.any()


def test_early_segment_does_not_use_full_day_eligibility():
    raw = hourly()
    raw.loc[6:, 'PM25'] = np.nan
    result = cutoff_state(raw, Mapper())
    assert result.pm_mean_01_06.iloc[0] == 3.5
    assert pd.isna(result.pm_mean_01_20.iloc[0])
    assert result.pm_contributing_stations.iloc[0] == 0


def test_duplicate_pre_cutoff_station_hour_is_rejected():
    raw = hourly()
    with pytest.raises(ValueError):
        cutoff_state(pd.concat([raw, raw.iloc[:1]]), Mapper())


def test_audit_catches_upwind_and_full_day_qc_dependencies():
    assert fc.dependency('pm_upwind_lag1')[0] == 'future_weather'
    assert fc.dependency('state_pm_early6_lag1')[0] == 'unfinished_previous_day_state'
    assert fc.dependency('pm_lag2')[0] == 'availability_unproven'
    with pytest.raises(ValueError, match='Unclassified'):
        fc.dependency('unreviewed_feature')
