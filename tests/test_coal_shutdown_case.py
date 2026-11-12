import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import coal_shutdown_case
from clicomap.dashboard.policy_process_cases import load as load_cases
from scripts.research.reproduce_yeongdong_shutdown import daily_pairs
from scripts.research.reproduce_yeongdong_weather import compute as compute_weather


def test_observations_match_same_hour_and_never_fill_a_missing_day():
    d1, d2 = pd.Timestamp('2017-06-01'), pd.Timestamp('2017-06-02')
    hours = range(1, 25)
    data = pd.DataFrame((date, hour, station, value) for date, near_limit in ((d1, 18), (d2, 24))
                        for hour in hours for station, value in (
                            ('near', hour if hour <= near_limit else np.nan),
                            ('reference', hour+1 if hour >= 7 else np.nan)))
    data.columns = ['date', 'hour', 'station', 'PM25']
    daily = daily_pairs(data, '2017-06', 'PM25', 1, 'near', 'reference')
    assert daily.paired_hours[:3].tolist() == [12, 18, 0]
    assert daily.valid_day[:3].tolist() == [False, True, False]
    assert daily.near.isna()[:3].tolist() == [True, False, True]
    assert (daily.near.iloc[1], daily.reference.iloc[1]) == (15.5, 16.5)


def test_ledger_recomputes_both_years_and_keeps_evidence_scopes():
    daily, replay, _, external, _ = coal_shutdown_case.load()
    assert len(daily) == 552 and not daily.duplicated(['date', 'pollutant']).any()
    assert sum(item['source_rows'] for item in replay['sources']) == 8832
    assert daily.loc[~daily.valid_day, ['near', 'reference', 'gap']].isna().all().all()
    pm = daily.loc[daily.pollutant.eq('PM25')]
    assert pm.loc[pm.date.dt.strftime('%Y-%m').eq('2017-06'), 'valid_day'].sum() == 23
    monthly = pm.groupby(pm.date.dt.strftime('%Y-%m')).gap.mean()
    calculated = (monthly['2017-06']-monthly['2017-05'])-(monthly['2016-06']-monthly['2016-05'])
    actual = replay['summary']['PM25']['seasonal_gap_change']
    assert actual == pytest.approx(calculated)
    assert actual == pytest.approx(-4.9582404103)
    assert external['emissions']['scope'] == '충남 보령·서천 4기'
    assert external['emissions']['pm25_equivalent_tonnes'] == 141
    assert external['government']['estimated_pm25_reduction'] == 0.3
    figure = coal_shutdown_case.observed_figure(pm, 2017, 'µg/m³')
    assert all(trace.connectgaps is False for trace in figure.data)
    assert figure.layout.shapes[0].x0 == '2017-06-01'


def test_ledger_rejects_a_changed_csv_and_allows_windows_line_endings(monkeypatch, tmp_path):
    for name in ('replay.json', 'protocol.json', 'published.json', 'daily-observations.csv'):
        data = (coal_shutdown_case.BUNDLE/name).read_bytes().replace(b'\r\n', b'\n')
        (tmp_path/name).write_bytes(data.replace(b'\n', b'\r\n'))
    monkeypatch.setattr(coal_shutdown_case, 'BUNDLE', tmp_path)
    assert len(coal_shutdown_case.load()[0]) == 552
    (tmp_path/'daily-observations.csv').write_bytes(b'wrong archive')
    with pytest.raises(ValueError, match='자료 지문'):
        coal_shutdown_case.load()


def test_weather_sensitivity_recomputes_from_matched_public_observations():
    record, ledger = coal_shutdown_case.load_weather()
    reproduced = compute_weather(ledger)
    assert {key: record[key] for key in reproduced} == reproduced
    assert reproduced['matched_days'] == 102
    assert reproduced['days_by_month'] == {'2016-05': 30, '2016-06': 27, '2017-05': 25, '2017-06': 20}
    estimates = reproduced['estimates']
    assert estimates['observed_gap']['gap_change_ug_m3'] == pytest.approx(-4.94142873)
    assert estimates['weather_and_background']['gap_change_ug_m3'] == pytest.approx(-3.05577179)
    assert record['meteorology']['rainfall_numeric_days_both_sites'] == 36
    assert sum(source['source_rows'] for source in record['meteorology']['sources']) == 244


def test_case_from_public_cases_switches_between_observation_calculation_and_sources():
    app = AppTest.from_string('from clicomap.dashboard.policy_process_cases import render\nrender()',
                              default_timeout=25).run()
    case = next(item for item in load_cases() if item['id'] == 'yeongdong_shutdown_2017')
    app.selectbox[0].set_value(case).run()
    assert not app.exception
    assert len(app.get('plotly_chart')) == 1 and len(app.get('download_button')) == 1
    app.get('button_group')[1].set_value(2016).run()
    assert any('2016년 6월 같은 달 비교 기간' in item.value for item in app.caption)
    app.get('button_group')[0].set_value('비교 계산').run()
    assert not app.exception
    assert any('-4.96 µg/m³' in item.value for item in app.markdown)
    assert any('기상·배경농도 반영 후 -3.06 µg/m³' in item.value for item in app.markdown)
    assert any('같은 102일' in item.value and '-4.94 µg/m³' in item.value for item in app.caption)
    assert app.dataframe[0].value['유효 관측일'].tolist() == ['31/31일', '29/30일', '25/31일', '23/30일']
    app.selectbox(key='yeongdong_pollutant').set_value('NO2').run()
    assert any('-1.01 ppb' in item.value for item in app.markdown)
    assert all('기상·배경농도 반영 후' not in item.value for item in app.markdown)
    app.get('button_group')[0].set_value('시행·연구 근거').run()
    assert not app.exception
    assert any('가동중단 대상 8기' in item.value and '2,845 MW' in item.value for item in app.markdown)
    assert any('26 → 22' in item.value and '0.3 µg/m³' in item.value for item in app.markdown)
    assert any('3.7–4.4 µg/m³' in item.value for item in app.markdown)
