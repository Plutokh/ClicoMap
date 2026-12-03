from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.sasang_road_review import ASSUMPTIONS, HISTORY, KIND, OBSERVATIONS, OPERATIONS, columns, read


RESOURCES = {'regions': [{'code': '26530', 'name': '부산광역시 사상구'}, {'code': '26500', 'name': '부산광역시 수영구'}],
             'capss': None, 'versions': {}}
OPEN = '부산 사상구입니다. 정책 보고서 숫자를 공개 설명회 전에 재검산합니다. 도로 청소 효과의 기준량과 입력값을 문서에 함께 내려받을 수 있나요?'


def ask(text, previous=None, **kwargs):
    return respond(previous, text, RESOURCES, today='2026-11-19', **kwargs)


def test_work_sample_and_air_are_bound_to_the_actual_dates_and_coverage():
    sample = read()['operations']
    assert sample['dates'] == {'2021-01-04': 205, '2023-09-14': 66}
    assert sample['rows'] == 271 and sample['distinct'] == 125
    state = ask(OPEN)
    result = state['result']
    assert state['route'] == KIND and result['document']['primary'] == ASSUMPTIONS
    assert [row['동일 표기 행'] for row in result['tables'][OPERATIONS]] == [3, 8, 1]
    assert [item['value'] for item in result['metrics']] == [48.23, 29.41]
    assert result['tables'][OBSERVATIONS][0]['정책 적용·미적용 예측'] == '연결 근거 없음'
    html = exports(result)['html'].split('재현 가능한 계산 기록')[0]
    assert '학장동 1,208÷24' in html and 'www.data.go.kr/data/15154400/fileData.do' in html
    corrupt = deepcopy(result)
    corrupt['metrics'][0]['value'] = 0
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(corrupt)


def test_week_uses_common_days_and_source_checks_stay_linked_to_followups():
    state = ask('실제 관측과 예측을 한 표에서 구분해주세요.', ask(OPEN))
    state = ask('정책 기간을 하루에서 일주일로 바꿔도 단위를 유지하는지 확인해주세요.', state)
    result = state['result']
    assert result['document']['primary'] == OBSERVATIONS
    assert [item['value'] for item in result['metrics']] == [34.71, 27.02]
    assert [item['basis'] for item in result['metrics']] == ['유효 공통일 7/7일', '유효 공통일 3/7일']
    assert '단위는 µg/m³' in result['summary']
    assert result['document']['totals']['pm10']['sum'] == pytest.approx(242.9375)
    assert any('242.9375 ÷ 7 ≈ 34.71' in row.expression for row in columns(result)[1])
    assert [row['date'] for row in result['document']['days'] if row['pairs']['pm25'] is not None] == [
        '2021-01-04', '2021-01-05', '2021-01-07']
    saved = ask('저장했던 결과를 다시 열 때 같은 모형과 자료가 사용됐는지 알려주세요.', state)
    assert '모두 일치합니다' in saved['result']['summary']
    assert all(row['대조'] == '일치' for row in saved['result']['tables'][HISTORY][1:])
    assert saved['result']['adapter_request']['fields']['prior']['seal'] == result['seal']


def test_other_scope_and_empty_pollutant_do_not_turn_into_zero_effect():
    state = ask(OPEN)
    outside = ask('2023년 9월 14일 실제 관측으로 바꿔주세요.', state)
    assert outside['result'] is None and '2021년 1월 4~10일' in outside['clarification']['prompt']
    changed = ask('1월 8일부터 10일까지 PM2.5로 볼게요.', state)
    assert changed['result']['metrics'][1]['value'] is None
    assert changed['result']['document']['totals']['pm25']['days'] == 0
    assert changed['result']['tables'][OPERATIONS] == []
    assert ask('부산 수영구로 바꿔서 일평균을 보여줘.', changed)['route'] != KIND


def test_structured_llm_sees_only_the_current_source_inputs(monkeypatch):
    from clicomap.assistant import provider

    calls = []

    def verify(_prompt, payload, _schema, **_):
        calls.append(payload)
        assert set(payload) == {'question', 'source_inputs'}
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', verify)
    state = ask(OPEN, config=object(), use_llm=True)
    state = ask('일주일로 바꿔주세요.', state, config=object(), use_llm=True)
    assert state['extraction']['applied_fields'] == {'period': ['2021-01-04', '2021-01-10']}
    assert state['result']['metrics'][0]['value'] == 34.71
    assert len(calls) == 2
