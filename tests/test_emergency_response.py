import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.emergency_response import HISTORY
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'31140','name':'울산광역시 남구'},{'code':'11680','name':'서울특별시 강남구'}]
OPENING = '울산 남구입니다. 고농도 예보 때 경유차 제한과 공장 가동조정을 함께 할지 논의 중입니다. '
BUDGET = OPENING+'각각 하루 1,500만원, 2,000만원이면 예산 1억에서 동시 시행을 며칠 할 수 있어요?'
COMPARE = '하루 최대 한 조치만 가능하면 놓치는 고농도일과 비용이 어떻게 달라질까요?'
WINDOW = '2025-01-19~2025-01-27'
CRITERION = '30㎍/㎥ 초과'
PRIORITY = '차량 운행제한 우선'


def ask(*questions, state=None, **options):
    for question in questions:
        state = respond(state,question,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='emergency_response'
    return state


def test_budget_and_followup_apply_to_the_same_region_and_measures():
    state = ask(BUDGET,'두 조치 비용은 둘 다 실제 하루당 지출 가정입니다.')
    assert [r['value'] for r in state['result']['metrics']]==[2,35_000_000,30_000_000]
    assert state['fields']['costs']=={'traffic':15_000_000,'industry':20_000_000}
    assert '⌊100,000,000 ÷ 35,000,000⌋ = 2 일' in [row.expression for row in build(state['result'])[1]]
    waiting = ask(COMPARE,state=state)
    assert waiting['pending_recheck']['keys']==['window']
    assert any(spec.key=='traffic' and value==15_000_000 for spec,value,_ in checklist(waiting,REGIONS))
    complete = ask(WINDOW,CRITERION,PRIORITY,state=waiting)
    a,b = complete['result']['tables']['운영안 비교']
    assert [x['미대응 고농도일'] for x in (a,b)]==[2,2]
    assert [x['예측 오탐일'] for x in (a,b)]==[1,1]
    assert [x['오탐일 집행액(원)'] for x in (a,b)]==[0,15_000_000]
    assert a['미탐일 집행액(원)']==b['미탐일 집행액(원)']==0
    assert [x['총 집행액(원)'] for x in (a,b)]==[70_000_000,45_000_000]
    assert validate_result(json.loads(exports(complete['result'])['json']))==complete['result']
    revised = ask('예산만 5천만원으로 바꿔줘.',state=complete)
    assert [x['미대응 고농도일'] for x in revised['result']['tables']['운영안 비교']]==[3,2]
    earlier = ask('2023-01-06~2023-01-07',state=complete)
    assert '보관 점예측의 대상일' in earlier['clarification']['prompt']
    assert earlier['result']==complete['result'] and earlier['fields']==complete['fields']


def test_notices_show_holiday_scope_without_an_imputed_forecast_or_cost():
    state = ask(OPENING+'일별 예측을 실제 발령 내역으로 착각하지 않도록 근거를 구분해 주세요.')
    result = state['result']
    first,second = result['tables']['실제 발령 공고와 당일 관측']
    assert first['공고 등록일']=='2023-01-05'
    assert '5등급' in first['차량'] and '휴일 차량 제한 미시행'==second['차량']
    assert first['울산 남구 당일 24시간 평균 PM2.5(㎍/㎥)']==pytest.approx(57.387379)
    assert second['울산 남구 당일 24시간 평균 PM2.5(㎍/㎥)']==pytest.approx(55.909722)
    assert first['관측 포함 측정소']==second['관측 포함 측정소']==6
    assert '755' in exports(result)['html'] and '753' in exports(result)['html']
    assert ask(BUDGET,HISTORY)['result']['tables']==result['tables']


def test_ai_requires_all_grounded_inputs_before_mutating_existing_analysis(monkeypatch):
    state = ask(BUDGET,COMPARE,WINDOW,CRITERION,PRIORITY)
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:{'input_ids':[]})
    config = provider.Connection('https://api.groq.com/openai/v1','test','test')
    held = ask('예산만 5천만원으로 바꿔줘.',state=state,config=config,use_llm=True)
    assert held['extraction']['interpreter']=='llm_rejected'
    assert held['result']==state['result'] and held['fields']==state['fields']


def test_standalone_cost_replay_collects_short_replies_and_preserves_a_valid_plan():
    state = ask(OPENING+'미탐과 오탐 때 든 예산을 각각 표에 보여주세요.')
    assert state['pending_recheck']['keys']==['budget']
    state = ask('1억원','차량 운행제한 하루 1,500만원.','2,000만원',state=state)
    assert state['fields']['costs']=={'traffic':15_000_000,'industry':20_000_000}
    audit = ask(WINDOW,'PM2.5 30μg/m³를 넘는 날',state=state)
    assert audit['pending_recheck']['keys']==['priority']
    result = ask('차량 먼저',state=audit)
    assert result['result']['tables']['운영안 비교'][1]['오탐일 집행액(원)']==15_000_000
    held = ask('예측 상한 기준으로 바꿔줘.',state=result)
    assert '보관 점예측 기준' in held['clarification']['prompt'] and held['result']==result['result']
