import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.pm_outlook import load_outlook
from clicomap.data_access.pm_outlook_local import load_local_holdout
from clicomap.reporting.outlook_validation import threshold_summary


def test_new_period_recomputes_accuracy_and_preserves_distinct_missing_dates():
    original, _, parent = load_outlook(DataPaths.from_environment())
    ledger, protocol, traces = load_local_holdout(parent)
    assert len(ledger) == 184 and protocol['dates'] == ['2026-05-01', '2026-07-31']
    expected = {'41115': (90, 79, 1, 4.3128835466), '47130': (92, 77, 0, 3.5536483956)}
    for region, rows in ledger.groupby('region'):
        score = threshold_summary(rows)
        matched, inside, high, error = expected[region]
        assert (score['observed'], score['within'], score['high']) == (matched, inside, high)
        assert score['mae'] == pytest.approx(error)
    assert ledger.loc[ledger.observed.isna(), 'date'].tolist() == [pd.Timestamp('2026-05-20')]
    assert ledger.loc[ledger.center.isna(), 'date'].tolist() == [pd.Timestamp('2026-05-21')]
    first = ledger.loc[ledger.date.eq('2026-05-01')].set_index('region')
    archived = original.loc[original.date.eq('2026-05-01')].set_index('region')
    for field in ('center', 'hybrid_lower', 'hybrid_upper'):
        assert first[field].tolist() == pytest.approx(archived.loc[first.index, field].tolist(), abs=3e-5)
    assert traces['41115']['date'] == '2026-05-02'
    assert traces['41115']['center'] == pytest.approx(18.0178304)
    assert '47130' not in traces


def test_region_view_can_switch_periods_without_generalizing_absent_high_observations():
    app = AppTest.from_string('from clicomap.dashboard.adopted_model_view import render_overview\nrender_overview()',
                              default_timeout=20).run()
    app.get('button_group')[0].set_value('지역별 관측 대조').run()
    region = app.selectbox(key='adopted_validation_region')
    region.set_value('41115').run()
    assert not app.exception
    assert [item.value for item in app.metric] == ['4.31 µg/m³', '79/90일', '1일']
    assert any('36.4' in item.value and '44.3 µg/m³' in item.value for item in app.markdown)
    assert any('직전 96일' in item.value for item in app.markdown)
    app.selectbox(key='adopted_validation_region').set_value('47130').run()
    assert not app.exception
    assert [item.value for item in app.metric] == ['3.55 µg/m³', '77/92일', '0일']
    assert any('고농도 성능을 평가할 수 없습니다' in item.value for item in app.caption)
    app.get('button_group')[1].set_value('1~4월').run()
    assert not app.exception and not app.metric
    assert any('2026-01-01~2026-04-30' in item.value for item in app.caption)
