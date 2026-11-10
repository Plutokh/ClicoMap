from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_uncertainty_intake import BACK, models, requested
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_paired_uncertainty import assessment, build
from clicomap.reporting.regional_forecast import exports, validate_result
from portfolio_support import resources


PAIR = ['timestral_pm', 'boosted_pm']


def fixture():
    days = [(date(2026, 1, 1) + timedelta(days=index)).isoformat() for index in range(35)]
    rows = []
    for method, bounds in zip(PAIR, [(15, 19, 25), (24, 27, 30)], strict=True):
        for day in days:
            row = dict(date=day, model=method, horizon=1, observed=20., selected=True,
                       latest_observation_date=(date.fromisoformat(day) - timedelta(days=1)).isoformat())
            for region in ('31140', '26440'):
                rows.append(dict(row, region=region, lower=bounds[0], predicted=bounds[1], upper=bounds[2]))
    return dict(start=days[0], end=days[-1], input_clock={'horizon': 1}, daily=rows)


def test_deterministic_paired_dates_and_small_sample_protection():
    source = fixture()
    report = build(source, PAIR)
    assert report['pairs'] == 70 and report['dates'] == 35 and report['occupied_weeks'] == 5
    assert report['valid_draws'] == 1000
    assert [row['change'] for row in report['rows']] == [-6, 100, -76]
    assert [row['range'] for row in report['rows']] == [[-6, -6], [100, 100], [-76, -76]]
    assert all(assessment(row) == '첫 방법 우세' for row in report['rows'])
    assert build(source, PAIR) == report
    flipped = build(source, list(reversed(PAIR)))
    assert [row['change'] for row in flipped['rows']] == [6, -100, 76]
    sparse = deepcopy(source)
    for row in sparse['daily']:
        row['selected'] = row['date'] <= '2026-01-04'
    assert all(row['range'] is None and row['change'] is not None for row in build(sparse, PAIR)['rows'])
    source['daily'][0]['observed'] = 21.
    with pytest.raises(ValueError, match='관측값'):
        build(source, PAIR)


def test_pair_intake_uses_order_and_asks_for_unconfirmed_method():
    assert requested('Timestral과 비선형 회귀의 차이가 얼마나 확실한가?')
    assert not requested('차이의 불확실성은 빼줘')
    assert models('비선형 회귀와 Timestral') == (list(reversed(PAIR)), None)
    assert models('Timestral') == (PAIR[:1], models('')[1])
    assert models('비선형 회귀', PAIR[:1]) == (PAIR, None)


def test_real_archive_rechecks_pair_and_replays_the_full_export(monkeypatch):
    from streamlit.testing.v1 import AppTest

    def forbidden(*args, **kwargs):
        raise AssertionError('Compare the archive with local parsing')

    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)

    def ask(state, text):
        return respond(state, text, resources(), today='2026-11-10', use_llm=True, config=object())

    start = ask(None, '울산 남구 2026년 1월부터 4월까지 보관 예보 차이의 불확실성 비교해줘')
    assert start['result'] is None and '예보 두 가지' in start['clarification']['prompt']
    selected = ask(start, 'Timestral과 비선형 회귀')
    assert selected['result'], selected.get('clarification')
    changed = ask(selected, '고농도일 포함률로 볼게')
    assert changed['result'], changed.get('clarification')
    doc = changed['result']['document']
    report = doc['paired_uncertainty']
    assert report['pair'] == PAIR and report['horizon'] == 1
    assert 0 < report['pairs'] < 120 and '포함률' in changed['result']['summary']
    a, b = (next(row for row in doc['focus_scores'] if row['model'] == model) for model in PAIR)
    assert report['rows'][0]['change'] == pytest.approx(a['mae']-b['mae'])
    assert report['rows'][1]['change'] == pytest.approx(100*(a['coverage']-b['coverage']))
    result = changed['result']
    assert validate_result(result) == result
    files = exports(result)
    assert '예보 차이 범위' in files['html'] and json.loads(files['json'])['document']['paired_uncertainty'] == report
    falsified = deepcopy(result)
    falsified['document']['paired_uncertainty']['rows'][0]['change'] += 1
    falsified['seal'] = fingerprint({key: value for key, value in falsified.items() if key != 'seal'})
    with pytest.raises(ValueError, match='원자료 재생'):
        validate_result(falsified)
    newer = ask(changed, '하루 지연으로 볼게')
    assert newer['result']['document']['paired_uncertainty']['horizon'] == 2
    under = ask(changed, '과소예측 비율로 볼게')
    assert '과소예측 비율' in under['result']['summary']
    under_report = under['result']['document']['paired_uncertainty']
    assert under_report['rows'][-1]['metric'] == 'underprediction'
    assert under_report['rows'][-1]['change'] == pytest.approx(100*(a['under_rate']-b['under_rate']))
    restored = ask(changed, BACK)
    assert restored['result']['document']['display_intent'] == 'accuracy'

    app = AppTest.from_string('import streamlit as st\n'
                              'from clicomap.dashboard.regional_forecast_answer import render\n'
                              'render(st.session_state.result)', default_timeout=60)
    app.session_state['result'] = result
    app.run()
    assert not app.exception and app.subheader[0].value == '예보 차이의 불확실성'
    assert list(app.dataframe[0].value.columns) == ['지표', '첫 방법 − 둘째', '95% 차이 범위', '판단']
