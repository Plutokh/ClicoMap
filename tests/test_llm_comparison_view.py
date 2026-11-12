import csv
from hashlib import sha256
from io import StringIO
import json
from statistics import mean

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard.llm_comparison_view import case_figure, export, load
from scripts.research.prepare_llm_policy_benchmark import compare


def test_real_external_reply_is_bound_to_the_unchanged_blind_packet():
    evidence = load()
    bodies = evidence['downloads']
    receipt = evidence['receipt']
    assert sha256(bodies['input-packet.json'].encode()).hexdigest() == receipt['prompt_sha256']
    assert sha256(bodies['chatgpt-raw.txt'].encode()).hexdigest() == receipt['response_sha256']
    assert json.loads(bodies['chatgpt-raw.txt']) == evidence['replies']['chatgpt_web']['predictions']
    assert evidence['report'] == compare(evidence['truth'], receipt['prompt_sha256'], evidence['replies'])
    assert len(evidence['packet']['cases']) == 24
    assert all(set(row) == {'case_id', 'pm25'} and len(row['pm25']) == 96 for row in evidence['packet']['cases'])
    rows = list(csv.DictReader(StringIO(export(evidence).decode('utf-8-sig'))))
    assert len(rows) == 24
    for model in ('chatgpt_web', 'timestral_pm', 'persistence'):
        errors = [float(row[model])-float(row['observed']) for row in rows]
        metrics = evidence['report']['results'][model]['matched']
        assert mean(abs(error) for error in errors) == pytest.approx(metrics['mae'])
        assert sum(float(row['observed']) > 35 >= float(row[model]) for row in rows) == metrics['high_missed']
    figure = case_figure(evidence, 'PM-13')
    assert len(figure.data[0].y) == 96 and figure.data[0].x[-1] == 0
    assert figure.data[-1].x == (1,)
    assert figure.data[-1].y[0] == pytest.approx(51.4265873015873)


def test_benchmark_view_shows_actual_scores_and_high_day_failures():
    app = AppTest.from_string('from clicomap.dashboard.llm_comparison_view import render\nrender()').run()
    assert not app.exception
    table = app.dataframe[0].value
    assert table.iloc[0]['예측 방식'] == 'ChatGPT 웹 Default'
    assert table.iloc[0]['평균오차 (µg/m³)'] == 9.97
    assert table.iloc[0]['고농도 놓침'] == '5/6'
    app.segmented_control[0].set_value('문항별 대조').run()
    assert not app.exception
    app.checkbox[0].check().run()
    app.selectbox[0].set_value('PM-13').run()
    assert not app.exception and len(app.get('plotly_chart')) == 1
    assert any('실제 51.43' in item.value for item in app.caption)
