import json
from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.data_access.neighbor_pm import load_archive
from clicomap.planning.neighbor_pm import station_day, wind_day
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_input_policy import rows


PREFIX='충남 서산시입니다. 인접 당진시에서 산업 가동이 줄면 서산 측정소도 반응할 수 있습니다. '
WINTER=PREFIX+'두 지역의 2025년 겨울 관측을 함께 보면 정책 효과를 어떻게 나눌 수 있나요?'
GROUP='해안과 내륙 측정소는 따로 보고 싶어요.'
JAN='2025년 1월만 봐줘.'
REVERSE=PREFIX+'바람이 반대로 바뀐 날을 빼면 관측 평균이 얼마나 달라져요?'
WEST='서풍 계열 제외'
WIND_CITY='당진 바람을 기준으로 바꿔줘.'
INLAND='내륙만 보고 싶어요.'
GRAPH='날짜별 그래프로 보여줘.'
ALIGN=PREFIX+'기상과 배출량 자료를 같은 날짜로 맞추려면 어떤 조건이 필요하죠?'
NO_WIND='바람 필터를 해제해줘.'
FULL='기간을 2024년 12월~2025년 2월로 변경해줘.'
ATTRIBUTION=PREFIX+'지역 내부 배출과 넘어온 오염을 구분할 자료를 보여주세요.'
DEC='2025년 12월만 비교해줘.'


def run(*questions, **options):
    state=None
    for text in questions:
        state=respond(state,text,{},today='2026-11-18',**options)
    return state


def work(state):
    return state['result']['document']['work']


def test_winter_does_not_choose_an_arbitrary_period_and_keeps_two_groups():
    opening=run(WINTER,GROUP)
    assert opening['route']=='neighbor_pm' and opening['result'] is None
    assert '2024년 12월~2025년 2월' in opening['clarification']['prompt']
    assert opening['fields']['group']=='both'
    state=run(WINTER,GROUP,JAN)
    ocean,inland=(work(state)['groups'][name] for name in ('coastal','inland'))
    assert (ocean['overall']['days'],inland['overall']['days'])==(31,25)
    assert ocean['overall']['seosan']==pytest.approx(13.23387097)
    assert ocean['overall']['gap']==pytest.approx(14.4740692337)
    assert '247 ÷ 24 ≈ 10.29 µg/m³' in [item.expression for item in build(state['result'])[1]]


def test_filter_pairs_use_the_same_eligible_days_before_and_keep_other_groups():
    clarifies=run(WINTER,JAN,REVERSE)
    assert '어느 방향' in clarifies['clarification']['prompt']
    state=run(WINTER,JAN,REVERSE,WEST)
    w=work(state);ocean=w['groups']['coastal'];inland=w['groups']['inland']
    assert (w['pm_days'],w['wind_days'])==(31,30)
    assert (ocean['overall']['days'],ocean['before']['days'],ocean['after']['days'])==(31,29,20)
    assert (inland['overall']['days'],inland['before']['days'],inland['after']['days'])==(25,23,17)
    assert ocean['change']==pytest.approx(-0.07144694698) and inland['change']==pytest.approx(0.8789193321)
    assert ocean['rows'][0]['paired'] and ocean['rows'][0]['wind']['hours']==15 and ocean['rows'][0]['excluded'] is None
    assert '31 − 2 (방향 미확인) − 9 (방향 제외) = 20일' in [item.expression for item in build(state['result'])[1]]
    changed=run(WINTER,JAN,REVERSE,WEST,WIND_CITY,INLAND)
    assert work(changed)['wind_city']=='44270'
    assert set(work(changed)['groups'])=={'inland'} and work(changed)['groups']['inland']['after']['days']==15
    restored=run(WINTER,JAN,REVERSE,WEST,NO_WIND,FULL)
    assert work(restored)['days']==90 and work(restored)['excluded_direction'] is None


def test_uncovered_comparison_preserves_pm_and_never_invents_wind():
    state=run(WINTER,DEC,WEST)
    assert work(state)['wind_days']==0 and work(state)['groups']['coastal']['overall']['days']>0
    assert work(state)['groups']['coastal']['after']['gap'] is None
    assert '2025년 1월' in state['clarification']['prompt']


def test_reference_only_does_not_create_a_policy_estimate_and_downloads_replay():
    state=run(ATTRIBUTION)
    assert not state['clarification'] and state['result']['metrics']==[]
    assert '배출원을 바꿔 돌린 대기모의' in state['messages'][-1]['content']
    state=run(WINTER,JAN,WEST,GRAPH)
    result=state['result']
    packet=exports(result)
    assert '날짜별 관측' in packet['csv'].decode('utf-8-sig')
    validate_result(json.loads(packet['json']))
    assert {row['처리 방식'] for row in rows(result)} >= {'필수 입력','모형 기준','파생 출력','별도 근거 필요'}
    tampered=deepcopy(result);tampered['tables']['기간 평균'][0]['공통 일수']=99
    with pytest.raises(ValueError,match='재현'):
        validate_result(tampered)


def test_raw_data_does_not_replace_the_time_or_calm_threshold():
    assert len(load_archive()['daily'])==121
    assert station_day([100,17,24,1,24])['mean'] is None
    assert wind_day([48,0,24])['from_deg']==270
    assert wind_day([-48,0,24])['from_deg']==90
    assert wind_day([0,1,24])['from_deg'] is None


def test_provider_receives_only_candidate_input_and_failure_leaves_previous_fields(monkeypatch):
    calls=[]
    def verify(_,payload,schema,**opts):
        assert set(payload) <= {'question','source_inputs','validation_feedback'}
        assert all(item['quote'] in payload['question'] for item in payload['source_inputs'])
        calls.append(payload)
        return dict(input_ids=[item['id'] for item in payload['source_inputs']])
    monkeypatch.setattr(provider,'request_json',verify)
    config=provider.Connection('https://api.groq.com/openai/v1','mock','key')
    state=run(WINTER,JAN,REVERSE,WEST,use_llm=True,config=config)
    assert len(calls)==4 and applied_ai_inputs(state)==2 and 'ai_reply' not in state
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:dict(input_ids=[]))
    held=respond(state,WIND_CITY,{},use_llm=True,config=config)
    assert held['fields']==state['fields'] and held['result'] is None
    assert held['extraction']['interpreter']=='llm_rejected' and held['history']
