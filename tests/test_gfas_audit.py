import numpy as np
import pandas as pd
import pytest
from scipy.sparse import csr_matrix

from clicomap.pipeline.gfas_audit import check_csv, check_combined_csv, overlay_recompute


def csv_rows():
    return pd.DataFrame({
        'sgg_code': ['11110', '11120'], 'emission_date_utc': ['2020-02-29'] * 2,
        'period_end_utc': ['2020-03-01T00:00:00Z'] * 2,
        'earliest_kst_midnight_target_date': ['2020-03-02'] * 2,
        'pm25_flux_kg_m2_s': [0., np.nan], 'pm25_emission_kg_utc_day': [0., np.nan],
        'complete_spatial_coverage': [True, False],
    })


def checked(frame):
    return check_csv(frame, pd.to_datetime(['2020-02-29']), ['11110', '11120'])


def test_audit_handles_leap_day_and_distinguishes_zero_from_missing():
    frame = checked(csv_rows())
    assert len(frame) == 2 and frame.pm25_flux_kg_m2_s.iloc[0] == 0
    assert pd.isna(frame.pm25_flux_kg_m2_s.iloc[1])


def test_audit_rejects_missing_repeated_or_incorrect_district_days():
    frame = csv_rows()
    with pytest.raises(ValueError, match='product'):
        checked(frame.iloc[:1])
    with pytest.raises(ValueError, match='duplicate'):
        checked(pd.concat([frame, frame.iloc[:1]]))
    with pytest.raises(ValueError, match='product'):
        checked(frame.assign(emission_date_utc='2020-02-28'))


def test_audit_rejects_date_offset_and_missingness_corruption():
    frame = csv_rows()
    with pytest.raises(ValueError, match='period-end'):
        checked(frame.assign(period_end_utc='2020-02-29T00:00:00Z'))
    with pytest.raises(ValueError, match=r'D\+2'):
        checked(frame.assign(earliest_kst_midnight_target_date='2020-03-01'))
    with pytest.raises(ValueError, match='missingness'):
        checked(frame.assign(pm25_emission_kg_utc_day=0.))
    with pytest.raises(ValueError, match='coverage flag'):
        checked(frame.assign(complete_spatial_coverage=True))
    with pytest.raises(ValueError, match='Invalid'):
        checked(frame.assign(pm25_flux_kg_m2_s=np.inf))


def test_overlay_audit_mass_units_and_missing_contributor_propagation():
    # Synthetic arithmetic only: disjoint 2 m² and 3 m² polygons.
    matrix = csr_matrix([[2., 0.], [0., 3.]])
    flux = np.array([[[4., np.nan]], [[0., 5.]]])
    mean, mass = overlay_recompute(flux, matrix, np.array([2., 3.]))
    np.testing.assert_array_equal(mean, [[4., np.nan], [0., 5.]])
    np.testing.assert_array_equal(mass, [[8 * 86400., np.nan], [0., 15 * 86400.]])


def test_combined_csv_retains_exact_floats_and_detects_real_changes():
    import io
    frame = csv_rows()
    frame['pm25_flux_kg_m2_s'] = [np.pi * 1e-11, np.e * 1e-13]
    frame['pm25_emission_kg_utc_day'] = [np.pi * 1000, np.e * 1000]
    frame['complete_spatial_coverage'] = True
    expected = checked(frame)
    dates, codes = pd.to_datetime(['2020-02-29']), ['11110', '11120']
    checked_copy = check_combined_csv(io.StringIO(expected.to_csv(index=False)), expected, dates, codes)
    pd.testing.assert_frame_equal(checked_copy, expected, check_exact=True)
    changed = expected.copy()
    changed.loc[0, 'pm25_emission_kg_utc_day'] += 1
    with pytest.raises(AssertionError):
        check_combined_csv(io.StringIO(changed.to_csv(index=False)), expected, dates, codes)
