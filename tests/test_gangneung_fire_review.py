from copy import deepcopy
import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.gangneung_fire_review import AFTER, ALIGNMENT, EVIDENCE, EVENING, KIND, OVERVIEW, columns


OPEN = '강원 강릉시입니다. 산불 연기와 복구장비 매연이 같은 주에 관측되었습니다. 지역 정책 효과를 볼 때 산불 연기가 영향을 준 날을 어떻게 처리하나요?'
AFTER_QUESTION = '불길이 진압된 뒤 이틀도 따로 보고 싶어요.'
EVENING_QUESTION = '강원 강릉시입니다. 산불 연기와 복구장비 매연이 같은 주에 관측되었습니다. 연기가 유입된 저녁 시간만 제외하면 비교가 나아지나요?'
ALIGN_QUESTION = '강원 강릉시입니다. 산불 연기와 복구장비 매연이 같은 주에 관측되었습니다. 위성 화점과 지상 측정소 농도를 어느 시각으로 맞추나요?'
EVIDENCE_QUESTION = '강원 강릉시입니다. 산불 연기와 복구장비 매연이 같은 주에 관측되었습니다. 산불 영향 판단과 장비 전환 효과의 근거를 따로 보여주세요.'
RESOURCES = {'regions': [{'code':'42150', 'name':'강원특별자치도 강릉시'}, {'code':'42170', 'name':'강원특별자치도 동해시'}],
             'capss': None, 'versions': {}}


def ask(question, state=None, **kwargs):
    return respond(state, question, RESOURCES, today='2026-11-19', **kwargs)


def test_fire_periods_use_complete_common_observation_hours_and_show_dust():
    result = ask(OPEN)['result']
    assert result['kind'] == KIND and result['document']['primary'] == OVERVIEW
    doc = result['document']
    assert doc['dust'] == [f'2023-04-{day:02d}' for day in range(11, 15)]
    assert doc['periods']['fire']['pm10'] == dict(sum=485, hours=7, mean=485/7)
    assert [row['황사 목측일에 속한 시간 수'] for row in result['tables'][OVERVIEW]] == [0, 7, 48, 0]
    assert 'PM10 485÷7' in columns(result)[1][1].expression
    html = exports(result)['html']
    assert 'PM10 485÷7' in html and 'dust-obs-days' in html and 'firms.modaps.eosdis.nasa.gov' in html
    validate_result(json.loads(exports(result)['json']))
    corrupted = deepcopy(result)
    corrupted['document']['periods']['fire']['pm10']['mean'] = 0
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(corrupted)


def test_after_time_can_use_two_distinct_anchors_and_calendar_or_elapsed_hours():
    following = ask(AFTER_QUESTION, ask(OPEN))
    assert following['result']['document']['primary'] == AFTER
    assert [row['PM10 (µg/m³)'] for row in following['result']['tables'][AFTER]] == [229.56, 68.54]
    immediate = ask('주불 진화 직후 48시간을 보여주세요.', following)
    doc = immediate['result']['document']
    assert doc['clock'] == 'elapsed' and doc['anchor'] == 'after_main'
    assert doc['periods']['after_main']['pm10'] == dict(sum=10860, hours=47, mean=10860/47)
    assert doc['periods']['after_archive']['pm25']['hours'] == 48
    assert [row['황사 목측일에 속한 시간 수'] for row in immediate['result']['tables'][AFTER]] == [47, 10]
    assert '10,860÷47' in columns(immediate['result'])[1][0].expression
    archive = ask('산림청 통계 종료 기준으로 볼게요.', immediate)
    assert archive['result']['document']['clock'] == 'elapsed' and archive['result']['document']['anchor'] == 'after_archive'
    assert '86.35' in archive['result']['summary']


def test_hour_filters_keep_counts_units_and_do_not_fabricate_zero():
    first = ask(EVENING_QUESTION)
    result = first['result']
    assert result['document']['primary'] == EVENING
    assert result['tables'][EVENING][0]['공통 시간 변화'] == '24 → 18'
    assert result['tables'][EVENING][0]['제외 평균 (µg/m³)'] == 60.64
    assert result['tables'][EVENING][1]['제외 평균 (µg/m³)'] == 14.19
    changed = ask('4월 11일 오후 5시부터 밤 11시를 제외해줘.', first)
    assert changed['fields']['evening'] == [17,23]
    assert changed['result']['tables'][EVENING][0]['제외 평균 (µg/m³)'] == 76.25
    dry = ask('황사 목측일을 빼줘.', changed)
    assert dry['result']['document']['mask']
    assert '유효 관측이 없습니다' in dry['result']['summary']
    assert all(row['제외 평균 (µg/m³)'] is None for row in dry['result']['tables'][EVENING])
    assert ask('2022년 강릉 산불을 보여줘.', first)['result'] is None
    assert ask('강원 동해시로 관측을 바꿔줘.', first)['route'] != KIND
    site_question = '강릉시 산불 복구 공사에서 먼지 억제제를 쓸 때 물 사용료와 하천 영향을 같이 봐주세요.'
    assert ask(site_question)['route'] != KIND and ask(site_question, first)['route'] != KIND


def test_satellite_utc_is_joined_to_the_containing_hour_and_wind_keeps_its_own_time():
    state = ask(ALIGN_QUESTION)
    result = state['result']
    assert result['document']['primary'] == ALIGNMENT
    alignment = result['document']['alignment']
    assert alignment['utc'] == '2023-04-11T04:04:00+00:00'
    assert alignment['detected'] == '2023-04-11T13:04:00+09:00'
    assert alignment['detected_rows'] == 11 and alignment['type0_rows'] == 10
    assert alignment['interval']['hour'] == 14
    assert alignment['interval']['stations']['632131'] == [362414, 52, 9]
    assert alignment['interval']['stations']['632132'] == [363134, 77, 27]
    assert alignment['wind']['direction'] == 270 and alignment['wind']['speed_m_s'] == 10.3
    assert '04:04 + 9시간 = 13:04' in columns(result)[1][0].expression
    scope = ask(EVIDENCE_QUESTION, state)['result']
    assert scope['document']['primary'] == EVIDENCE
    assert next(row for row in scope['tables'][EVIDENCE] if '복구장비' in row['자료·조건'])['구분'] == '추가 자료 필요'


def test_optional_llm_confirms_only_the_inputs_from_each_message(monkeypatch):
    from clicomap.assistant import provider

    calls = []
    def verify(_prompt, payload, _schema, **kwargs):
        calls.append(payload)
        assert set(payload) == {'question', 'source_inputs'}
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', verify)
    initial = ask(OPEN, config=object(), use_llm=True)
    assert 'evening' not in initial['extraction']['applied_fields']
    answer = ask('주불 진화 직후 48시간을 보여주세요.', initial, config=object(), use_llm=True)
    assert answer['extraction']['applied_fields'] == {'after': 'after_main', 'clock': 'elapsed', 'view': AFTER}
    assert len(calls) == 2
