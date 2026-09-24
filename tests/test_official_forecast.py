"""Official bulletin selection and a short-term A/B journey without live API calls."""
from copy import deepcopy
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

from clicomap.utils import airkorea_forecast as api
from clicomap.dashboard import official_forecast as ui, current_air, decision_support
from clicomap.planning.documents import dumps, document_for_save
from planning_support import doc

NOW = datetime(2026, 9, 24, 12, tzinfo=api.KST)


def row(day='2026-09-24', issue='2026-09-24 11시 발표', grade='서울 : 보통,부산 : 좋음', **extra):
    return dict(informCode='PM25', informData=day, dataTime=issue, informGrade=grade,
                informCause='대기 정체와 확산', informOverall='전국 발표 원문', **extra)


def response(items=None, count=None, code='00'):
    items = [] if items is None else items
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
        json=lambda: {'response': {'header': {'resultCode': code},
             'body': {'items': items, 'totalCount': len(items) if count is None else count}}})


def test_latest_issue_per_day_and_pollutant_not_response_order():
    older = row(issue='2026-09-24 05시 발표', grade='서울 : 나쁨')
    wrong = dict(row(grade='서울 : 매우나쁨'), informCode='PM10')
    selected = api.select_forecasts([older, row(day='2026-09-25'), wrong, row()], '서울', NOW)
    assert len(selected) == 2
    assert all(r['grades'] == {'서울': '보통'} and r['status'] == 'ok' for r in selected)
    assert selected[0]['issued_at'] == '2026-09-24T11:00:00+09:00'
    assert selected[0]['cause'] == '대기 정체와 확산'


@pytest.mark.parametrize('grade', ['', '서울 : -', '서울 : 알수없음', '부산 : 좋음', '서울 : 보통,서울 : 나쁨'])
def test_missing_or_conflicting_latest_grade_never_fills_from_older(grade):
    results = api.select_forecasts([row(issue='2026-09-24 05시 발표'), row(grade=grade)], '서울', NOW)
    assert results[0]['status'] == 'no_grade'
    assert results[0]['grades']['서울'] is None
    assert not api.period_coverage(results, '2026-09-24', '2026-09-24')[0]['available']


@pytest.mark.parametrize('stamp', ['2026-09-24', 'bad', '2026-09-24 25시 발표', '2026-09-24 17시 발표'])
def test_invalid_or_future_issue_not_latest(stamp):
    assert api.select_forecasts([row(issue=stamp)], '서울', NOW)[0]['status'] == 'invalid_time'


def test_duplicate_bulletins_and_24_hour_staleness():
    assert api.select_forecasts([row(), row()], '서울', NOW)[0]['status'] == 'ok'
    assert api.select_forecasts([row(), row(grade='서울 : 나쁨')], '서울', NOW)[0]['status'] == 'conflict'
    old = api.select_forecasts([row(issue='2026-09-23 11시 발표')], '서울', NOW)
    assert old[0]['status'] == 'stale'
    assert not api.period_coverage(old, '2026-09-24', '2026-09-24')[0]['available']


def test_official_subregions_stay_separate_and_exact():
    data = [row(grade='경기남부 : 보통,경기북부 : 나쁨,영서 : 좋음,영동 : 보통,광주 : 나쁨')]
    selected = api.select_forecasts(data, '경기', NOW)
    assert selected[0]['grades'] == {'경기남부': '보통', '경기북부': '나쁨'}
    assert api.select_forecasts(data, '강원', NOW)[0]['grades'] == {'영서': '좋음', '영동': '보통'}
    partial = api.select_forecasts([row(grade='경기남부 : 보통,광주 : 나쁨')], '경기', NOW)
    assert partial[0]['grades']['경기북부'] is None and partial[0]['status'] == 'no_grade'


def test_coverage_uses_every_evaluation_date_not_only_returned_dates():
    rows = [row(day='2026-09-23'), row(), row(day='2026-09-25'), row(day='2026-10-01')]
    selected = api.select_forecasts(rows, '서울', NOW)
    coverage = api.period_coverage(selected, '2026-09-24', '2026-09-30')
    assert len(coverage) == 7 and sum(r['available'] for r in coverage) == 2
    assert coverage[-1] == {'date': '2026-09-30', 'available': False}
    assert api.period_coverage(selected, '2026-09-26', '2026-09-24') == []


def test_transport_filters_mixed_pollutants_and_rejects_partial_data(monkeypatch):
    calls = []
    def get(url, **kwargs):
        calls.append(kwargs)
        return response([dict(row(), informCode='PM10'), row()])
    monkeypatch.setattr(api.requests, 'get', get)
    result = api.fetch_daily_bulletins('2026-09-24', 'private')
    assert result == {'status': 'ok', 'items': [row()]}
    assert calls[0]['params']['informCode'] == 'PM25'
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response([row()], count=2))
    assert api.fetch_daily_bulletins('2026-09-24', 'private')['status'] == 'response'


@pytest.mark.parametrize(('code', 'expected'), [('30', 'auth'), ('22', 'quota'), ('99', 'response')])
def test_transport_service_errors(monkeypatch, code, expected):
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response(code=code))
    assert api.fetch_daily_bulletins('2026-09-24', 'private') == {'status': expected, 'items': []}


def test_transport_xml_network_missing_key_and_empty(monkeypatch):
    def not_json():
        raise ValueError('not JSON')
    xml = SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=not_json,
        text='<OpenAPI_ServiceResponse><returnReasonCode>30</returnReasonCode></OpenAPI_ServiceResponse>')
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: xml)
    assert api.fetch_daily_bulletins('2026-09-24', 'private')['status'] == 'auth'
    def failure(*a, **k):
        raise requests.ConnectionError('private-key-containing-URL')
    monkeypatch.setattr(api.requests, 'get', failure)
    assert api.fetch_daily_bulletins('2026-09-24', 'private') == {'status': 'network', 'items': []}
    assert api.fetch_daily_bulletins('2026-09-24', '')['status'] == 'missing_key'
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response())
    assert api.fetch_daily_bulletins('2026-09-24', 'private')['status'] == 'empty'


def test_cache_separates_keys_days_and_retries_yesterday_only_for_empty(monkeypatch):
    calls = []
    def fetch(day, key):
        calls.append((day, key))
        return {'status': 'empty' if day == '2026-09-24' else 'ok', 'items': [row()]}
    monkeypatch.setattr(ui, 'fetch_daily_bulletins', fetch)
    ui._fetch.clear()
    ui._fetch('2026-09-24', 'one', _api_key='first')
    ui._fetch('2026-09-24', 'one', _api_key='first')
    assert calls == [('2026-09-24', 'first'), ('2026-09-23', 'first')]
    ui._fetch('2026-09-24', 'two', _api_key='second')
    ui._fetch('2026-09-25', 'one', _api_key='first')
    assert len(calls) == 5
    ui._fetch.clear('2026-09-24', 'one', _api_key='first')
    ui._fetch('2026-09-24', 'one', _api_key='first')
    assert len(calls) == 7
    monkeypatch.setattr(ui, 'fetch_daily_bulletins', lambda *a: {'status': 'auth', 'items': []})
    assert ui._fetch('2026-09-26', 'one', _api_key='first')['status'] == 'auth'
    ui._fetch.clear()


@pytest.fixture
def live(app, monkeypatch):
    monkeypatch.setattr(decision_support, '_load_observed', lambda *a: (None, pd.DataFrame()))
    monkeypatch.setattr(current_air, 'get_api_key', lambda: '')
    monkeypatch.setattr(ui, 'get_api_key', lambda: 'test-private-key')
    day = datetime.now(api.KST).date()
    issue = (datetime.now(api.KST) - timedelta(hours=1)).strftime('%Y-%m-%d %H시 발표')
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'ok', 'items': [
        row(day=day.isoformat(), issue=issue), row(day=(day + timedelta(days=1)).isoformat(), issue=issue)]})
    app.radio(key='pw_mode').set_value('short_term').run()
    return app


def test_automatic_forecast_period_region_and_mode_preserve_plans(live, monkeypatch):
    app = live
    assert not app.exception
    assert any(m.value == '보통' and '서울' in m.label for m in app.metric)
    assert any('공식 예보 확인 2/7일' in m.value for m in app.markdown)
    app.date_input(key='pw_end_date').set_value(date.today() + timedelta(days=1)).run()
    assert any('공식 예보 확인 2/2일' in m.value for m in app.markdown)
    app.button(key='pw_copy_b').click().run()
    before = deepcopy(doc(app, 'short_term'))
    app.run()
    assert doc(app, 'short_term') == before
    assert 'test-private-key' not in dumps(document_for_save(before))
    assert 'official_forecast' not in dumps(document_for_save(before))
    app.radio(key='pw_mode').set_value('long_term').run()
    assert not any(m.value == '#### 공식 PM2.5 예보와 대응기간' for m in app.markdown)
    app.radio(key='pw_mode').set_value('short_term').run()
    assert doc(app, 'short_term') == before
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'auth', 'items': []})
    app.run()
    assert not app.exception and any('대기오염정보 API' in w.value for w in app.warning)
    assert not any(m.value == '보통' for m in app.metric)
    assert doc(app, 'short_term') == before


def test_live_panel_does_not_break_empty_evaluation_date(live):
    live.date_input(key='pw_start_date').set_value(None).run()
    assert not live.exception
    assert live.button(key='pw_calculate').disabled


def test_switch_back_to_saved_key_removes_session_override(app, monkeypatch):
    monkeypatch.setattr(current_air, '_fetch', lambda *a, **k: {'status': 'auth', 'items': []})
    app.session_state['airkorea_api_key'] = 'obsolete-session-key'
    app.radio(key='pw_mode').set_value('short_term').run()
    before = deepcopy(doc(app, 'short_term'))
    app.button(key='airkorea_use_saved').click().run()
    assert not app.exception
    assert 'airkorea_api_key' not in app.session_state
    assert app.text_input(key='airkorea_key_entry').value == ''
    assert doc(app, 'short_term') == before
