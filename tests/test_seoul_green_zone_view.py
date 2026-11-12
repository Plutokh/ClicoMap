import csv
from io import StringIO

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.seoul_green_zone_view import export, load


def test_saved_observations_reproduce_the_displayed_matched_day_contrast():
    case = load()
    rows = case['daily']
    key = 'traffic_hours'
    main = case['metrics'][key]['reference']['main']
    changes = {}
    for phase, expected in [('before', 21), ('after', 21)]:
        pairs = {(row['month_day'], row['year']): row for row in rows if row['phase'] == phase}
        same = [day for day, year in pairs if year == 2018 and all(
            pairs[day, y][key+'_'+arm] is not None for y in (2018, 2019) for arm in ('center', 'reference'))]
        assert len(same) == expected
        for y in (2018, 2019):
            for arm in ('center', 'reference'):
                changes[phase, y, arm] = sum(pairs[day, y][key+'_'+arm] for day in same)/len(same)
    growth = {(y, arm): 100*(changes['after', y, arm]/changes['before', y, arm]-1)
              for y in (2018, 2019) for arm in ('center', 'reference')}
    net = (growth[2019, 'center']-growth[2019, 'reference'])-(growth[2018, 'center']-growth[2018, 'reference'])
    assert net == pytest.approx(main['net'])
    assert len(list(csv.DictReader(StringIO(export(rows).decode('utf-8-sig'))))) == 168
    missing = case['metrics']['no2']['reference']['main']
    assert missing['status'] == 'insufficient_days' and missing['before_days'] == 13 and missing['net'] is None


def test_browser_controls_keep_insufficient_coverage_distinct_from_zero():
    app = AppTest.from_string('from clicomap.dashboard.seoul_green_zone_view import render\nrender()').run()
    assert not app.exception and len(app.get('plotly_chart')) == 1
    assert any('21/28일' in caption.value for caption in app.caption)
    app.selectbox[0].set_value('no2').run()
    assert not app.exception and any('유효일이 부족' in item.value for item in app.info)
    app.selectbox[1].set_value('neighbors').run()
    assert not app.exception and any('+4.94ppb' in caption.value for caption in app.caption)
