from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_state import result_revision
from clicomap.assistant.grounded_reply import turn_extraction
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.region_intake import resolve
from clicomap.assistant.turn_scope import policy_part
from clicomap.data_access.voc import load_voc
from portfolio_support import resources


TODAY = '2026-11-19'
BOILER = '서울 강남구에서 보일러 80대만 교체할 때 감축량 알려줘.'
WINTER = ('서울 강남구에서 친환경 보일러 80대를 2027년 10월부터 교체하면 '
          '겨울 석 달과 연간 감축량을 각각 보고 싶어요.')
WEATHER = '부산 내일 비 오나요? 우산만 챙길지 알려줘요.'
STOCKS = '투자 수익 300%라고 친구가 그러던데 주식 종목 추천해줘'
PET = '아 이건 말고 고양이 사진 얘기하자'
VOC = 'VOC 용제 기준 사용량 1,000L, 대안 사용량 1,200L, 기준 함유량 300g/L, 대안 함유량 100g/L.'


@pytest.fixture
def material():
    data = resources()
    data['regions'].extend([
        {'code': '26350', 'name': '부산광역시 해운대구'},
        {'code': '41281', 'name': '경기도 고양시 덕양구'},
        {'code': '41285', 'name': '경기도 고양시 일산동구'},
    ])
    return data


def _send(material, questions, first=None, **kwargs):
    for question in questions:
        first = respond(first, question, material, today=TODAY, **kwargs)
    return first


@pytest.mark.parametrize('question', [WEATHER, STOCKS, PET, '부산 내일 날씨',
                                      '내일 부산에 비 올까요? 차량으로 출근하려고요.',
                                      '내일 점심 메뉴 추천해줘.', '주말 저녁에 뭐 먹을까요?'])
def test_unrelated_turn_does_not_apply_region_date_percentage_or_call_groq(monkeypatch, material, question):
    monkeypatch.setattr(provider, 'request_json', lambda *args, **kwargs: pytest.fail('Unrelated Groq request'))
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    fresh = _send(material, [question], config=config, use_llm=True)
    assert fresh['route'] is None and fresh['fields'] == {} and fresh['question'] == ''
    assert fresh['result'] is None and '범위 밖' in fresh['messages'][-1]['content']

    draft = _send(material, [WINTER])
    held = _send(material, [question], first=draft, config=config, use_llm=True)
    for key in ('route', 'fields', 'clarification', 'question', 'extraction', 'history', 'result'):
        assert held[key] == draft[key]
    assert draft['clarification']['prompt'] in held['messages'][-1]['content']
    assert turn_extraction(held) == {}

    calculated = _send(material, [CONFIRM], first=held)
    validate_result(calculated['result'])
    assert '25.56kg' in calculated['result']['summary']
    saved = _send(material, [question], first=calculated, config=config, use_llm=True)
    assert saved['view_request'] == '대화'
    assert saved['result'] == calculated['result']
    assert saved['history'] == calculated['history']
    assert result_revision(saved) == result_revision(calculated)


@pytest.mark.parametrize('wording', [
    '주식 얘기는 됐고 ' + BOILER,
    '내일 부산에 비 올까? 그리고 ' + BOILER,
    BOILER + ' 별개로 주가도 알려줘.',
])
def test_mixed_turn_preserves_policy_scope_and_original_transcript(monkeypatch, material, wording):
    config = provider.connection('https://api.groq.com/openai/v1', 'openai/gpt-oss-120b', 'test-key')
    received = []

    def extract(instructions, payload, schema, **kwargs):
        received.append(payload['question'])
        return {'route': 'portfolio', 'updates': [{'key': 'boiler_quantity', 'value': 80, 'quote': '보일러 80대'}]}

    monkeypatch.setattr(provider, 'request_json', extract)
    draft = _send(material, [wording], config=config, use_llm=True)
    assert len(received) == 1 and BOILER.rstrip('.') in received[0].rstrip('.')
    assert '주식' not in received[0] and '주가' not in received[0] and '부산' not in received[0]
    assert draft['fields']['region'] == '11680' and draft['fields']['boiler_quantity'] == 80
    assert 'start' not in draft['fields']
    assert '평가할 연수' in draft['clarification']['prompt']
    assert draft['messages'][-2]['content'] == wording
    assert turn_extraction(draft)['message'] == wording
    calculated = _send(material, ['1년으로 해줘', CONFIRM], first=draft)
    validate_result(calculated['result'])
    assert '80대' in calculated['result']['summary']
    assert calculated['result']['adapter_request']['fields']['years'] == 1


@pytest.mark.parametrize('wording', [
    'NOx 좀 확 줄일 수 있는 걸로 해줘요.',
    '질소산화물 줄이는 데 효과가 제일 큰 대안이 뭐야?',
])
def test_colloquial_goal_only_asks_for_missing_conditions_and_reaches_calculation(material, wording):
    draft = _send(material, [wording])
    assert draft['fields']['objective'] == 'max_reduction' and draft['fields']['portfolio_goal'] == 'NOx'
    assert '어느 시도·시군구' in draft['clarification']['prompt']
    after_region = _send(material, ['서울 강남구'], first=draft)
    assert '평가할 연수' in after_region['clarification']['prompt']
    result_state = _send(material, ['3년 동안 공공지원금 예산 8천만원, 버스 최대 3대와 보일러 최대 60대로 비교해줘.', CONFIRM],
                         first=after_region)
    result = result_state['result']
    validate_result(result)
    assert result['document']['primary_pollutant'] == 'NOx'
    assert result['adapter_request']['fields']['budget_million'] == 80
    assert '3.752t' in result['summary']


def test_policy_weather_condition_and_actual_goyang_district_are_kept(material):
    combined = '비가 오면 살수를 제외하고 고양시 덕양구 도로 청소 15km의 PM10 감축량을 비교해줘.'
    assert policy_part(combined) == combined
    assert resolve(combined, material['regions']) == ('41281', None)
    assert resolve('고양이 보호소 공기청정기 효과를 계산해줘.', material['regions']) == (None, None)
    assert policy_part('맛집 얘기는 그만하고 아까 조건에서 예산만 1억원으로 바꿔줘.', continuing=True) == (
        '아까 조건에서 예산만 1억원으로 바꿔줘.')


def test_paused_inputs_are_not_modified_in_place(material):
    draft = _send(material, [WINTER])
    prior = deepcopy(draft)
    _send(material, [WEATHER], first=draft)
    assert draft == prior


@pytest.mark.parametrize('wording,changes,ignored', [
    ('대안 사용량 1,500L는 예시일 뿐이에요. 실제로는 기준 함유량을 200g/L로 바꿔줘.',
     {'base_content':200}, '1,500L'),
    ('대안 사용량만 800L로 바꿔줘. 대안 함유량 80g/L는 참고로만 적은 값이에요.',
     {'policy_quantity':800}, '80g/L'),
    ('기준 함유량을 200g/L로 바꿔줘. 대안 사용량 1,500L는 예시예요. 대안 함유량은 80g/L로 바꿔줘.',
     {'base_content':200,'policy_content':80}, '1,500L'),
    ('예시로 언급한 대안 사용량 1,500L는 입력하지 말고 기준 함유량을 200g/L로 바꿔줘.',
     {'base_content':200}, '1,500L'),
    ('대안 사용량 1,500L는 예시입니다 그리고 기준 함유량만 200g/L로 바꿔줘.',
     {'base_content':200}, '1,500L'),
    ('대안 사용량 1,500L는 예시이고 실제로는 기준 함유량만 200g/L로 바꿔줘.',
     {'base_content':200}, '1,500L'),
])
def test_explicit_examples_remain_in_transcript_and_out_of_model_inputs(material,wording,changes,ignored):
    material['voc'] = load_voc()
    started = _send(material,[VOC])
    result = _send(material,[wording],first=started)
    assert result['fields']=={**started['fields'],**changes} and not result['clarification']
    assert result['messages'][-2]['content']==wording
    assert ignored not in result['result']['adapter_request']['question']


def test_example_only_turn_preserves_pending_confirmation_and_later_value(material,monkeypatch):
    material['voc'] = load_voc()
    started = _send(material,[VOC.replace('대안 사용량 1,200L, ','')])
    assert started['pending_recheck']['keys']==['policy_quantity']
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('An example-only turn should stay read-only'))
    question = '1,500L는 설명용 예시예요.'
    held = _send(material,[question],first=started,use_llm=True,config=object())
    assert held['fields']==started['fields'] and held['result']==started['result']
    assert held['pending_recheck']==started['pending_recheck']
    assert held['messages'][-2]['content']==question and '예시로 기록' in held['messages'][-1]['content']
    result = _send(material,['800리터요.'],first=held)
    assert result['result']['metrics'][1]['value']==80 and not result['clarification']


def test_requested_hypothetical_remains_an_active_calculation(material):
    material['voc'] = load_voc()
    started = _send(material,[VOC])
    result = _send(material,['예시로 대안 사용량을 800L로 바꾸면 얼마나 줄어?'],first=started)
    assert result['result']['metrics'][1]['value']==80 and result['fields']['policy_quantity']==800


@pytest.mark.parametrize('sample',[
    '예시: 기준 사용량 1,900L, 대안 함유량 180g/L\n실제 적용값: ',
    '### 설명용 예시\n| 변수 | 값 |\n| 기준 사용량 | 1,900L |\n| 대안 함유량 | 180g/L |\n### 실제 조건\n',
    '[예시] 기준 사용량 1,900L, 대안 함유량 180g/L\n[실제 조건] ',
    '설명용 예시는 “기준 사용량 1,900L, 대안 함유량 180g/L”예요. 실제로는 ',
    '“기준 사용량 1,900L, 대안 함유량 180g/L”는 설명용 예시입니다. ',
    '기준 사용량 1,900L, 대안 함유량 180g/L는 둘 다 예시예요. ',
])
def test_grouped_examples_do_not_change_any_of_their_fields_or_quotes(material,sample):
    from clicomap.assistant.turn_scope import calculation_text

    material['voc'] = load_voc()
    started = _send(material,[VOC])
    wording = sample+'대안 사용량만 800L로 바꿔줘.'
    result = _send(material,[wording],first=started)
    assert result['fields']=={**started['fields'],'policy_quantity':800}
    assert not result['clarification'] and result['messages'][-2]['content']==wording
    operative = calculation_text(wording)
    assert all(token not in operative for token in ('1,900','180g/L'))
    assert '800L' in operative
    assert result['result']['metrics'][1]['value']==80


def test_explicit_change_before_a_comma_separated_example_list_is_kept(material):
    material['voc'] = load_voc()
    started = _send(material,[VOC])
    wording = '기준 함유량을 200g/L로 바꿔줘, 기준 사용량 1,900L, 대안 함유량 180g/L는 모두 예시예요.'
    result = _send(material,[wording],first=started)
    assert result['fields']=={**started['fields'],'base_content':200}
    assert result['result']['metrics'][0]['value']==200


def test_labelled_example_calculation_remains_available_and_example_only_stays_pending(material,monkeypatch):
    material['voc'] = load_voc()
    started = _send(material,[VOC])
    what_if = _send(material,['예시: 대안 사용량을 800L로 바꾸면 얼마나 줄어?'],first=started)
    assert what_if['result']['metrics'][1]['value']==80
    draft = _send(material,[VOC.replace('대안 사용량 1,200L, ','')])
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('The grouped example contains no active input'))
    wording = '설명용 예시:\n- 대안 사용량 1,900L\n- 대안 함유량 180g/L'
    waiting = _send(material,[wording],first=draft,use_llm=True,config=object())
    assert waiting['pending_recheck']==draft['pending_recheck'] and waiting['fields']==draft['fields']
    assert '예시로 기록' in waiting['messages'][-1]['content']


def test_annual_example_does_not_change_the_rate_and_groq_only_sees_days(material,monkeypatch):
    from clicomap.assistant.conversation_state import calculation_source

    started = _send(material,['가축 분뇨 처리량을 계산해줘. 하루 6톤을 연 250일 처리하면 연간 총량은 얼마야?'])
    calls = []

    def accept(_instructions,payload,_schema,**_kwargs):
        calls.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    text = '일일 처리량 10톤은 설명용 예시입니다. 실제로는 연간 실제 가동일수를 240일로 바꿔주세요.'
    calculated = _send(material,[text],first=started,config=object(),use_llm=True)
    assert calculated['fields']=={**started['fields'],'annual_operating_days':240}
    assert calculated['result']['document']['values']['annual_kg']==1_440_000
    request, = calls
    assert '10톤' not in request['question']
    assert [(row['key'],row['value']) for row in request['source_inputs']]==[('annual_operating_days',240)]
    assert turn_extraction(calculated)['message']==text
    confirmed, = calculation_source(calculated)['confirmed_inputs']
    assert confirmed['quote'] in text and '240일' in confirmed['quote']
