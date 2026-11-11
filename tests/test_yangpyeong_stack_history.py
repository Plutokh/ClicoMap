from pathlib import Path

import pytest

from clicomap.dashboard.yangpyeong_stack_case import figure
from clicomap.data_access import yangpyeong_stack_history as history


def test_all_observations_match_same_outlet_and_original_units():
    rows, _ = history.load()
    assert [row['측정기간'] for row in rows] == list(map(str, range(2019, 2026)))
    assert {row['배출구'] for row in rows} == {'1'}
    expected = (1.55, 13.16, 1.43, 0.16, 16.75, 2139, 10.65)
    for measure, mean_2024 in zip(history.MEASURES, expected, strict=True):
        values = history.series(rows, measure)
        assert values[5]['mean'] == mean_2024
    assert history.MEASURES['배출구 유량'][1] == '공표 단위 표준㎥'
    assert history.MEASURES['총부유먼지(TSP)'][1] == '공표 단위 밀리그램'


def test_changes_and_extrema_use_selected_pollutant():
    rows, _ = history.load()
    dust = history.series(rows, '총부유먼지(TSP)')
    sox = history.series(rows, '황산화물(SOx)')
    assert history.change_pct(dust[4]['mean'], dust[5]['mean']) == pytest.approx(-25.83732)
    assert history.change_pct(sox[4]['mean'], sox[5]['mean']) == pytest.approx(27.67857)
    assert history.change_pct(0, 1) is None
    assert figure(sox, 'ppm', False).data[0].y[-1] == 1.14
    assert figure(sox, 'ppm', True).data[1].y[-1] == 1700.46


def test_changed_extract_is_not_displayed(tmp_path, monkeypatch):
    altered = Path(tmp_path) / 'extract.csv'
    altered.write_bytes(history.DATA.read_bytes() + b'altered')
    monkeypatch.setattr(history, 'DATA', altered)
    with pytest.raises(ValueError, match='식별값'):
        history.load()


def test_budget_rows_are_not_a_second_total():
    assert history.OPERATING_BUDGET['대기오염 방지 약품'] == (100_000_000, 135_600_000)
    assert history.OPERATING_TOTAL == (1_390_158_000, 2_206_600_000)
    assert all(sum(column) < total for column, total in zip(zip(*history.OPERATING_BUDGET.values()), history.OPERATING_TOTAL))


def test_site_incineration_and_plant_disposal_have_different_boundaries():
    rows, _ = history.load_sludge()
    assert len(rows) == 84
    assert history.INCINERATED_TONNES[2023] == 11_410.2
    assert history.INCINERATED_TONNES[2024] == 12_102.4
    assert history.INCINERATOR_MAINTENANCE_MILLION_KRW[2024] == 2634
    assert 2025 not in history.INCINERATED_TONNES
    assert history.sludge_totals(rows, '2023-01', '2023-12')['disposed_t'] == 5246.36
    season = history.sludge_totals(rows, '2023-12', '2024-03')
    assert season == {'disposed_t': 1775.34, 'cost_krw': 271737060, 'cost_per_t': pytest.approx(153061.9825)}
