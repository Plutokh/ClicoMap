"""Opt-in constraints, physical outcomes and observed replay work in the real UI."""
from copy import deepcopy
import pandas as pd
from planning_support import doc, data
from clicomap.planning.documents import dumps, parse_document


def test_review_optional_inputs_calculate_stale_roundtrip_and_mode_preservation(app):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.checkbox(key='pw_review_enabled').check().run()
    assert not app.exception
    config = doc(app, 'short_term')['draft']['decision_review']
    assert config['budget_million_krw'] is None and config['max_restriction_days'] is None
    assert config['budget_outlay'] == {'A': None, 'B': None}
    app.number_input(key='pw_review_budget_million_krw').set_value(100.).run()
    app.number_input(key='pw_review_outlay_A').set_value(99.).run()
    app.text_area(key='pw_review_constraint_source').set_value('test budget').run()
    app.text_area(key='pw_review_note_A').set_value('예상 이동 불편').run()
    app.text_area(key='pw_review_nonmonetary_source').set_value('test interview assumption').run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception
    calc = doc(app, 'short_term')['calculation']
    assert calc['decision_review_result']['plans'][0]['status'] == 'pass'
    app.radio(key='pw_outcome_view').set_value('물리 단위 중심').run()
    assert app.radio(key='pw_outcome_view').value == '물리 단위 중심'
    # A new emergency plan uses acute reference values; no policy gives zero
    # expected cases, while chronic annual effects remain absent.
    assert not app.exception and any(m.label == '회피 사망 기대값' and m.value == '0.0000 건' for m in app.metric)
    assert not any(m.label == '사망위험 감소의 금전 환산' for m in app.metric)
    assert not calc['impact']['health_totals']
    restored, _ = parse_document(dumps(doc(app, 'short_term')), data.load_geography().sgg_code.tolist(), [])
    assert restored['calculation']['decision_review_result'] == calc['decision_review_result']
    app.number_input(key='pw_review_outlay_A').set_value(101.).run()
    assert doc(app, 'short_term')['calculation'] == calc
    assert any('이전 계산의 판단 조건' in w.value for w in app.warning)
    app.button(key='pw_calculate').click().run()
    assert not app.exception and doc(app, 'short_term')['calculation']['decision_review_result']['plans'][0]['status'] == 'fail'
    saved = deepcopy(doc(app, 'short_term')['draft']['decision_review'])
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert doc(app, 'short_term')['draft']['decision_review'] == saved
    app.checkbox(key='pw_review_enabled').uncheck().run()
    app.button(key='pw_calculate').click().run()
    assert not app.exception and 'decision_review_result' not in doc(app, 'short_term')['calculation']


def test_replay_dialog_paired_weather_and_date_selection(app, monkeypatch):
    from clicomap.dashboard import history_replay
    from clicomap.data_access.history_replay import prepare_history
    region = data.load_geography().sgg_code.iloc[0]
    daily = pd.DataFrame(dict(date=pd.date_range('2025-01-01', periods=31), sgg_code=region, pm25=[10.]*30+[100.]))
    weather = daily.drop(columns='pm25').assign(wind_speed_mean_ms=2., temperature_2m_c=-5.)
    monkeypatch.setattr(history_replay, '_load', lambda *_: prepare_history(daily, weather, region))
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception
    event_key = app.selectbox(key=f'pw_history_event_{region}').value
    from clicomap.data_access.policy_history import load_catalog
    event_day = next(e['date'] for e in load_catalog()['events'] if e['id'] == event_key)
    assert app.date_input(key=f'pw_replay_day_{region}').value == pd.Timestamp(event_day).date()
    # AppTest reruns the whole script for a dialog widget, whereas a real browser
    # reruns the dialog fragment. Reopen in the same run to inspect the new date.
    app.date_input(key=f'pw_replay_day_{region}').set_value(daily.date.iloc[-1].date())
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception and any('100.00' in m.value for m in app.markdown)
    app.date_input(key=f'pw_replay_day_{region}').set_value(daily.date.iloc[0].date())
    app.button(key='pw_history_replay_open').click().run()
    assert not app.exception and any('10.00' in m.value for m in app.markdown)
    assert any('같은 날의 X/Y' in c.value for c in app.caption)
    app.button(key=f'pw_replay_event_day_{region}').click().run()
    assert not app.exception and app.date_input(key=f'pw_replay_day_{region}').value == pd.Timestamp(event_day).date()
    app.date_input(key=f'pw_replay_day_{region}').set_value(None).run()
    assert not app.exception and any('날짜를 입력' in item.value for item in app.info)
    app.button(key=f'pw_replay_event_day_{region}').click().run()
    assert not app.exception and app.date_input(key=f'pw_replay_day_{region}').value == pd.Timestamp(event_day).date()
