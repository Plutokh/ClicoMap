from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.jeju_dust_review import COMPARISON, DAILY, EVIDENCE, FORECAST, KIND, columns


OPEN = '제주 제주시입니다. 봄철 황사와 도로 먼지 대응을 동시에 고려하고 있습니다. 황사가 있는 날과 없는 날의 PM10·PM2.5를 나눠 청소 효과를 볼 수 있나요?'
RESOURCES = {'regions': [{'code':'50110', 'name':'제주특별자치도 제주시'}, {'code':'50130', 'name':'제주특별자치도 서귀포시'}],
             'capss': None, 'versions': {}}


def ask(question, state=None, **kwargs):
    return respond(state, question, RESOURCES, today='2026-11-19', **kwargs)


def test_default_uses_the_published_dust_calendar_and_matching_valid_local_observations():
    result = ask(OPEN)['result']
    assert result['kind'] == KIND and result['document']['primary'] == COMPARISON
    doc = result['document']
    assert doc['year'] == 2024
    assert doc['events'] == ['2024-03-17', '2024-03-18', '2024-03-19', '2024-04-17',
                             '2024-04-18', '2024-04-19', '2024-04-20', '2024-05-12']
    pm10, pm25 = result['tables'][COMPARISON]
    assert (pm10['포함 평균 (µg/m³)'], pm10['제외 평균 (µg/m³)'], pm10['제외−포함 (µg/m³)']) == (38.24, 31.80, -6.44)
    assert (pm25['포함 평균 (µg/m³)'], pm25['제외 평균 (µg/m³)'], pm25['제외−포함 (µg/m³)']) == (16.80, 15.82, -0.97)
    assert (pm10['포함 일수'], pm10['제외 후 일수'], pm10['유효 목측일']) == (89, 81, 8)
    assert len(result['tables'][DAILY]) == 92
    assert '기록 없음' in {row['황사 목측'] for row in result['tables'][DAILY]}
    assert '3,403.5475÷89 → 2,575.7377÷81' in columns(result)[1][0].expression
    report = exports(result)
    assert '3,403.5475÷89' in report['html'] and 'dust-obs-days' in report['html']
    validate_result(json.loads(report['json']))
    corrupted = deepcopy(result)
    corrupted['metrics'][0]['value'] = 0
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(corrupted)


def test_user_updates_the_year_month_day_and_monitoring_network_without_pooling():
    initial = ask(OPEN)
    changed = ask('2025년으로 바꿔줘.', initial)
    first, second = changed['result']['tables'][COMPARISON]
    assert changed['result']['document']['events'] == ['2025-03-25']
    assert (first['포함 일수'], second['포함 일수']) == (87, 88)
    assert [row['제외−포함 (µg/m³)'] for row in (first, second)] == [-1.01, -0.25]
    april = ask('4월만 볼게요.', changed)
    assert april['result']['document']['year'] == 2025 and april['result']['document']['events'] == []
    assert [row['value'] for row in april['result']['metrics']] == [0, 0]
    point = ask('2024년 4월 17일 실제 농도를 보여줘.', april)
    assert point['result']['document']['primary'] == DAILY and len(point['result']['document']['days']) == 1
    assert [row['value'] for row in point['result']['metrics']] == [None, None]
    assert '176.69 µg/m³' in columns(point['result'])[2][0].expression
    road = ask('노형로로 바꿔주세요.', point)
    assert road['result']['document']['primary'] == DAILY
    assert road['result']['document']['sites'] == {'339211': '노형로'}
    assert len(road['result']['document']['events']) == 1
    assert ask('2026년 결과도 볼게요.', road)['result'] is None
    assert ask('서귀포시로 바꿔줘.', road)['route'] != KIND
    assert ask('제주시 내일 황사 예상돼요?', road)['route'] != KIND


def test_forecasts_stay_unlinked_and_evidence_routes_without_fabricating_the_missing_output():
    first = ask(OPEN)
    result = ask('예보일과 실제 관측일을 구분해주세요.', first)['result']
    assert result['document']['primary'] == FORECAST
    assert len(result['tables'][FORECAST]) == 8
    assert all(row['황사 목측'] == '기록 있음' and row['예보 원문·대상일'] == '미연결'
               for row in result['tables'][FORECAST])
    assert '발표 시각과 대상일' in result['summary']
    sources = ask('제주 제주시입니다. 황사 관측과 오염원 관측을 어떤 자료에서 확인하죠?', first)['result']
    assert sources['document']['primary'] == EVIDENCE
    assert '배출 인벤토리' in {row['구분'] for row in sources['tables'][EVIDENCE]}
    capability = ask('제주시에서 황사 예보가 있는 날에는 PM10과 PM2.5 예측을 따로 적용할 수 있어요?')
    assert capability['result'] is None and '두 물질 예측' in capability['clarification']['prompt']
    chosen = ask('2024년 봄 관측 비교', capability)
    assert chosen['result']['document']['primary'] == COMPARISON and chosen['result']['document']['year'] == 2024


def test_explicit_user_conditions_are_the_only_values_passed_to_optional_ai(monkeypatch):
    from clicomap.assistant import provider

    calls = []

    def confirm(_prompt, payload, _schema, **kwargs):
        calls.append(payload)
        assert set(payload) == {'question', 'source_inputs'}
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', confirm)
    state = ask(OPEN, use_llm=True, config=object())
    assert 'year' not in state['extraction']['applied_fields']
    state = ask('2025년 3월 고산리로 바꿔주세요.', state, use_llm=True, config=object())
    assert state['extraction']['applied_fields'] == {'year': 2025, 'months': [3], 'group': 'background'}
    assert state['result']['document']['sites'] == {'339312': '고산리'}
    assert len(calls) == 2
