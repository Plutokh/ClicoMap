import csv
from datetime import date
from hashlib import sha256
from io import StringIO
from math import log1p, sqrt
from statistics import mean

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import seoul_green_zone_view as view
from scripts.research.reproduce_seoul_green_zone_weather import match


def test_matching_uses_distinct_days_and_keeps_maximum_feasible_pairs():
    first = pd.DataFrame({'weather': [0.0, 0.8]}, index=['a', 'b'])
    last = pd.DataFrame({'weather': [0.1, -0.5]}, index=['c', 'd'])
    pairs = match(first, last, 1.0)
    assert {(left, right) for left, right, _ in pairs} == {('a', 'd'), ('b', 'c')}
    assert match(first, last + 10, 1.0) == []
    assert match(first.iloc[:0], last, 1.0) == []
    assert match(first, last.iloc[:0], 1.0) == []


def test_pair_export_retains_outcomes_weather_and_validity():
    case, weather = view.load(), view.load_weather()
    assert weather['observations_sha256'] == sha256(view.DATA.read_text(encoding='utf-8').encode()).hexdigest()
    assert len(weather['weather']) == 168
    rows = list(csv.DictReader(StringIO(view.export(view.weather_pair_rows(
        case, weather, 'traffic_hours', 'reference')).decode('utf-8-sig'))))
    assert len(rows) == 69
    for year in (2018, 2019):
        assert len({row[f'date_{year}'] for row in rows}) == len(rows)
    for row in rows:
        assert (date.fromisoformat(row['date_2018']).weekday() >= 5) == (
            date.fromisoformat(row['date_2019']).weekday() >= 5)
        squared = []
        for feature, transform in weather['protocol']['features'].items():
            first, last = (float(row[f'{feature}_{year}']) for year in (2018, 2019))
            difference = log1p(last) - log1p(first) if transform == 'log1p' else last - first
            squared.append((difference / weather['scales'][feature])**2)
        assert float(row['distance']) == pytest.approx(sqrt(mean(squared)))
        assert float(row['distance']) <= 1
    effects = {}
    for phase, count in [('before', 16), ('after', 15)]:
        eligible = [row for row in rows if row['phase'] == phase and row['complete_outcome'] == 'True']
        assert len(eligible) == count
        for year in (2018, 2019):
            for arm in ('center', 'reference'):
                effects[phase, year, arm] = mean(float(row[f'traffic_hours_{arm}_{year}']) for row in eligible)
    changes = {(year, arm): 100 * (effects['after', year, arm] / effects['before', year, arm] - 1)
               for year in (2018, 2019) for arm in ('center', 'reference')}
    delta = (changes[2019, 'center'] - changes[2019, 'reference']) - (changes[2018, 'center'] - changes[2018, 'reference'])
    assert delta == pytest.approx(weather['metrics']['traffic_hours']['reference']['main']['net'])


def test_weather_sensitivity_is_shown_next_to_calendar_comparison():
    app = AppTest.from_string('from clicomap.dashboard.seoul_green_zone_view import render\nrender()').run()
    assert not app.exception
    assert any('비슷한 날씨끼리 비교 **+0.11%p**' in caption.value for caption in app.caption)
    assert any('8,740대 → 383대' in item.value for item in app.markdown)
    app.selectbox[0].set_value('no2').run()
    assert not app.exception
    assert any('비슷한 날씨끼리 비교 **유효일 부족**' in caption.value for caption in app.caption)
    app.selectbox[1].set_value('neighbors').run()
    assert not app.exception
    assert any('비슷한 날씨끼리 비교 **+3.91ppb**' in caption.value for caption in app.caption)
