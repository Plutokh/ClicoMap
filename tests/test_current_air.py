"""Latest observation validity, API failure handling and real planning journeys."""
from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

from clicomap.utils import airkorea_current as api
from clicomap.dashboard import current_air as ui, decision_support
from clicomap.planning.documents import dumps, document_for_save, parse_document
from clicomap.planning.economics import validate_support
from planning_support import doc, data

NOW = datetime(2026, 9, 24, 10, tzinfo=api.KST)


def row(value='32', time='2026-09-24 09:00', city='종로구', sido='서울', **extra):
    return dict(pm25Value=value, dataTime=time, cityName=city, sidoName=sido, **extra)


def test_region_and_latest_hour_are_exact_not_province_mean():
    rows = [row('5', time='2026-09-24 08:00'), row(), row('100', city='중구'), row('500', sido='부산')]
    result = api.select_city_observation(rows, '서울', '종로구', NOW)
    assert result['pm25'] == 32 and not result['stale'] and not result['broader']
    assert api.select_city_observation(rows, '서울', '용산구', NOW)['status'] == 'no_region'
    baseline = api.baseline_from_observation(result, '11110')
    assert '09:00 KST' in baseline['source'] and '시군구 평균' in baseline['source']
    assert validate_support(dict(version=1, baseline=baseline))['baseline'] == baseline


@pytest.mark.parametrize('value', ['-', None, '', 'nan', 'inf', '-1', '5001'])
def test_missing_latest_never_falls_back_to_older_valid_value(value):
    result = api.select_city_observation([row('23', time='2026-09-24 08:00'), row(value)], '서울', '종로구', NOW)
    assert result['status'] == 'invalid_value'


def test_zero_quality_flags_duplicate_conflict_future_and_stale():
    assert api.select_city_observation([row('0')], '서울', '종로구', NOW)['pm25'] == 0
    assert api.select_city_observation([row(pm25Flag='장비점검')], '서울', '종로구', NOW)['status'] == 'invalid_value'
    assert api.select_city_observation([row('1'), row('2')], '서울', '종로구', NOW)['status'] == 'invalid_value'
    assert api.select_city_observation([row(time='2026-09-25 10:00')], '서울', '종로구', NOW)['status'] == 'invalid_time'
    assert api.select_city_observation([row(time='bad')], '서울', '종로구', NOW)['status'] == 'invalid_time'
    stale = api.select_city_observation([row(time='2026-09-23 24:00')], '서울', '종로구', NOW)
    assert stale['stale'] and stale['observed_at'].startswith('2026-09-24T00:00')


def test_city_fallback_is_explicit_and_missing_district_does_not_use_city():
    city = row(city='수원시', sido='경기')
    fallback = api.select_city_observation([city], '경기', '수원시장안구', NOW)
    assert fallback['broader'] and fallback['scope'] == '수원시'
    district = row('-', city='수원시 장안구', sido='경기')
    assert api.select_city_observation([city, district], '경기', '수원시장안구', NOW)['status'] == 'invalid_value'
    assert api.select_city_observation([row(city='세종특별자치시', sido='세종')], '세종', '세종시', NOW)['status'] == 'ok'


def response(items=None, code='00', total=None):
    items = [] if items is None else items
    return SimpleNamespace(status_code=200, raise_for_status=lambda: None,
        json=lambda: {'response': {'header': {'resultCode': code},
            'body': {'items': items, 'totalCount': len(items) if total is None else total}}})


def test_transport_paginates_and_auth_does_not_leak_key(monkeypatch):
    calls = []
    def get(url, params, timeout):
        calls.append(deepcopy(params))
        assert url.startswith('https://') and params['searchCondition'] == 'DAILY'
        return response([row()], total=2)
    monkeypatch.setattr(api.requests, 'get', get)
    assert len(api.fetch_city_observations('서울', 'private-key')['items']) == 2
    assert [c['pageNo'] for c in calls] == [1, 2]
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response(code='30'))
    assert api.fetch_city_observations('서울', 'private-key') == {'status': 'auth', 'items': []}
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response(code='22'))
    assert api.fetch_city_observations('서울', 'private-key')['status'] == 'quota'
    def failure(*a, **k):
        raise requests.ConnectionError('secret private-key in URL')
    monkeypatch.setattr(api.requests, 'get', failure)
    assert api.fetch_city_observations('서울', 'private-key') == {'status': 'network', 'items': []}
    assert api.fetch_city_observations('서울', '')['status'] == 'missing_key'


def test_xml_gateway_error_and_empty_data_are_distinct(monkeypatch):
    def not_json():
        raise ValueError('not json')
    xml = SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=not_json,
        text='<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>')
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: xml)
    assert api.fetch_city_observations('서울', 'key')['status'] == 'auth'
    monkeypatch.setattr(api.requests, 'get', lambda *a, **k: response())
    assert api.fetch_city_observations('서울', 'key')['status'] == 'empty'


def live_row(city='종로구', value='35'):
    return row(value, datetime.now(api.KST).replace(minute=0, second=0, microsecond=0).strftime('%Y-%m-%d %H:%M'), city)


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(decision_support, '_load_observed', lambda *a: (None, pd.DataFrame()))
    monkeypatch.setattr(ui, 'get_api_key', lambda: 'test-private-key')
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'ok', 'items': [live_row()]})


def test_auto_card_records_source_and_preserves_across_mode_and_json(app, live):
    app.radio(key='pw_mode').set_value('short_term').run()
    assert not app.exception
    assert any(m.value == '35 µg/m³' for m in app.metric)
    assert 'baseline' not in doc(app, 'short_term')['draft'].get('decision_support', {})
    app.button(key='airkorea_record').click().run()
    saved = deepcopy(doc(app, 'short_term')['draft']['decision_support']['baseline'])
    assert saved['pm25'] == 35 and 'KST' in saved['source']
    assert app.number_input(key='pw_ds_pm25_11110').value == 35
    app.radio(key='pw_mode').set_value('long_term').run()
    app.radio(key='pw_mode').set_value('short_term').run()
    assert doc(app, 'short_term')['draft']['decision_support']['baseline'] == saved
    original = document_for_save(doc(app, 'short_term'))
    serialized = dumps(original)
    assert 'test-private-key' not in serialized
    parsed, _ = parse_document(serialized, data.load_geography().sgg_code.tolist(), [])
    assert parsed == original


def test_outage_keeps_last_observation_label_but_disables_record_and_region_leak(app, live, monkeypatch):
    app.radio(key='pw_mode').set_value('short_term').run()
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'network', 'items': []})
    app.run()
    assert not app.exception
    assert any('마지막 성공' in m.label for m in app.metric)
    assert app.button(key='airkorea_record').disabled
    app.selectbox(key='pw_region').set_value('11140').run()
    assert not app.exception
    assert not any(m.value == '35 µg/m³' for m in app.metric)


def test_stale_observation_is_explicit_and_cannot_record(app, live, monkeypatch):
    old = live_row()
    old['dataTime'] = (datetime.now(api.KST) - timedelta(days=1)).strftime('%Y-%m-%d %H:%M')
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'ok', 'items': [old]})
    app.radio(key='pw_mode').set_value('short_term').run()
    assert not app.exception and app.button(key='airkorea_record').disabled
    assert any('이전 관측' in m.label for m in app.metric)


def test_session_connection_is_not_saved_in_plan(app, monkeypatch):
    monkeypatch.setattr(decision_support, '_load_observed', lambda *a: (None, pd.DataFrame()))
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'auth', 'items': []})
    app.radio(key='pw_mode').set_value('short_term').run()
    app.text_input(key='airkorea_key_entry').set_value('session-only-test-key')
    next(b for b in app.button if b.label == '이 세션에 연결').click().run()
    assert not app.exception
    assert app.session_state['airkorea_api_key'] == 'session-only-test-key'
    assert app.text_input(key='airkorea_key_entry').value == ''
    assert 'session-only-test-key' not in dumps(document_for_save(doc(app, 'short_term')))
    assert any('활용승인' in w.value for w in app.warning)


def test_cache_partitions_by_credentials_and_force_refresh(monkeypatch):
    calls = []
    def fetch(sido, key):
        calls.append((sido, key))
        return {'status': 'ok', 'items': [row()]}
    monkeypatch.setattr(ui, 'fetch_city_observations', fetch)
    ui._fetch.clear()
    ui._fetch('서울', 'identity-one', _api_key='first-key')
    ui._fetch('서울', 'identity-one', _api_key='first-key')
    ui._fetch('서울', 'identity-two', _api_key='second-key')
    assert len(calls) == 2
    ui._fetch.clear('서울', 'identity-one', _api_key='first-key')
    ui._fetch('서울', 'identity-one', _api_key='first-key')
    assert len(calls) == 3
    ui._fetch.clear()


def test_auto_refresh_does_not_change_recorded_plan(app, live, monkeypatch):
    app.radio(key='pw_mode').set_value('short_term').run()
    app.button(key='airkorea_record').click().run()
    saved = deepcopy(doc(app, 'short_term')['draft']['decision_support']['baseline'])
    monkeypatch.setattr(ui, '_fetch', lambda *a, **k: {'status': 'ok', 'items': [live_row(value='50')]})
    app.run()
    assert not app.exception
    assert any(m.value == '50 µg/m³' for m in app.metric)
    assert doc(app, 'short_term')['draft']['decision_support']['baseline'] == saved
    app.selectbox(key='pw_region').set_value('11140').run()
    assert app.number_input(key='pw_ds_pm25_11140').value is None


def test_date_without_hour_and_malformed_time_are_not_fresh():
    for items in ([row(time='2026-09-24')], [row(), row(time='invalid')]):
        assert api.select_city_observation(items, '서울', '종로구', NOW)['status'] == 'invalid_time'
