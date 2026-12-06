"""Replay dated outages and distinguish stock observations from route assumptions."""

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.data_access.coal_transfer import evidence
from clicomap.planning.coal_transfer import (
    COAL_REF, KICT_CHOICE, MATCHED_DROP, MATCHED_PUBLIC, ONE_LOT, OPEN_DROP, SAME_MASS, UNIFORM, assess,
)
from clicomap.reporting.coal_transfer import columns


REGIONS = [{'code':'44180','name':'충청남도 보령시'}]
INTRO = '충남 보령시입니다. 선탄장 컨베이어와 운반차가 같은 물량을 처리합니다. '
COMPARE = INTRO+'운반차를 줄이고 밀폐 컨베이어를 늘릴 때 매연과 비산먼지의 변화를 비교해주세요.'
OUTAGE = INTRO+'컨베이어 고장 때문에 두 달마다 트럭을 다시 쓰는 조건을 반영해주세요.'
INVENTORY = INTRO+'석탄 반입량과 재고가 바뀌면 처리량 변화와 정책 효과를 어떻게 나누죠?'
IDENTITY = INTRO+'동일 물량을 한 번만 계산하는 방법을 알려주세요.'
STOP = '고장은 1회당 3일로 봐주세요.'
DATES = ('평가 시작일 2027-01-01, 평가 기간 120일. 첫 고장일 2027-02-01. '
         '고장일 전체 운반차 한도 50톤/일. '+UNIFORM+'.')
ALLOCATION = '기준 처리량 12000톤. '+SAME_MASS+'. 기준 운반차 비중 100%, 대안 정상 운반차 비중 20%.'
TRUCK = 'PM10. 운반차 적재 중량 25톤/회, 운반차 왕복 거리 4km. '+KICT_CHOICE+'.'
DUST = (OPEN_DROP+'. '+COAL_REF+'. 개방 낙하점 평균 풍속 2.2m/s, 컨베이어 낙하 포집률 80%. '
        +MATCHED_DROP+'. 도로 재비산 계수 3g/km.')
LEDGER_NOX = ('기준 운반차 비중 100%, 대안 정상 운반차 비중 40%, 대안 계획 처리량 500000톤. NOx. '
              '운반차 적재 중량 25톤/회, 운반차 왕복 거리 4km. '+KICT_CHOICE+'.')


def ask(*turns, state=None, **options):
    for turn in turns:
        state = respond(state,turn,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='coal_transfer',(turn,state['route'])
    return state


def work(state):
    return state['result']['document']['work']


def test_outage_keeps_date_and_reevaluates_capacity_without_crediting_unmoved_coal():
    start = ask(COMPARE,STOP)
    assert start['fields']['stop_days']==3
    assert all(columns(start['result']))
    pending = ask(OUTAGE,STOP,DATES,ALLOCATION)
    down = work(pending)['outage']
    assert down['count']==6
    assert down['events']==[{'first':'2027-02-01','days':3},{'first':'2027-04-01','days':3}]
    assert (down['truck'],down['belt'],down['deferred'])==(2580,9120,300)
    assert work(pending)['after']['total_t']==11700
    rows = checklist(pending,REGIONS)
    text = to_question(rows,{'fallback':100})
    recovered = ask(text,state=pending)
    down = work(recovered)['outage']
    assert (down['truck'],down['belt'],down['deferred'])==(2880,9120,0)
    assert recovered['fields']['first_stop']==pending['fields']['first_stop']
    assert '114 × 20 + 6 × 100' in columns(validate_result(recovered['result']))[1][0].expression


def test_repeated_events_cover_each_calendar_day_once():
    fields = dict(mode='outages',mass=6100,same_mass=True,truck_before=100,truck_after=20,days=61,
                  start='2027-01-01',first_stop='2027-01-31',every_months=1,stop_days=32,
                  uniform=True,fallback=50)
    result = assess(fields)
    assert result['outage']['events'][1]=={'first':'2027-02-28','days':3}
    assert result['outage']['count']==31
    assert result['outage']['deferred']==1550
    assert sum(row['outage'] for row in result['outage']['rows'])==31


def test_inventory_reconciles_actuals_before_matching_a_process_and_separates_change():
    snapshot = evidence('인수식','2025-06')
    assert len(snapshot['series'])==18
    assert snapshot['record']['receipts_t']==531296
    assert snapshot['record']['balance_residual_t']==1
    state = ask(INVENTORY,'2025년 6월 인수식')
    assert work(state)['mass'] is None
    assert columns(state['result'])[1][0].expression.endswith('= 500,726 톤')
    state = ask(MATCHED_PUBLIC['receipts_t'],LEDGER_NOX,state=state)
    assert work(state)['mass']==531296
    split = work(state)['decomposition']
    assert split['net']==pytest.approx(1038.944256)
    assert split['quantity']+split['intensity']==pytest.approx(split['net'])
    assert split['quantity']==pytest.approx(68.7009792)
    old = validate_result(state['result'])
    assert old['document']['public']['meta']['source_sha256']==snapshot['meta']['source_sha256']
    update = ask('2025년 6월 건식',state=state)
    assert work(update)['mass'] is None
    assert work(update)['plan_mass'] is None
    assert update['result']['document']['public']['record']['receipts_t']==456938


def test_compare_same_material_separates_tailpipe_road_and_two_drop_points():
    state = ask(COMPARE,ALLOCATION,TRUCK,DUST)
    result = work(state)
    assert result['factors']['ap42']['moisture']==4.5
    assert result['factors']['ap42']['silt']==2.2
    assert result['factors']['truck_drop']==pytest.approx(.56/(4.5/2)**1.4)
    assert result['factors']['belt_drop']==pytest.approx(result['factors']['truck_drop']*.2)
    assert result['before']['layers']['tail']==pytest.approx(.8256)
    assert result['after']['layers']['tail']==pytest.approx(.16512)
    assert result['decomposition']['quantity']==0
    inputs,equations,analysis=columns(state['result'])
    assert '4.5 % (공개 참고)' in ' '.join(row.expression for row in inputs)
    assert '0.43' in equations[0].expression
    assert analysis[0].expression=='0.6605 kg'
    wet_inputs = state['fields']
    with pytest.raises(ValueError,match='건식'):
        assess({**wet_inputs,'public_basis':'건식','coal_ref':False,'moisture':4.5,'silt':2.2})


def test_serial_material_identity_needs_confirmation_and_provider_cannot_drop_an_input(monkeypatch):
    calls=[]

    def select(_prompt,request,_schema,**_):
        assert all(item['quote'] in request['question'] for item in request['source_inputs'])
        calls.append(request['question'])
        return {'input_ids':[row['id'] for row in request['source_inputs']]}

    monkeypatch.setattr('clicomap.assistant.provider.request_json',select)
    config = object()
    state = ask(IDENTITY,'기준 처리량 590톤.',use_llm=True,config=config)
    assert work(state)['unique'] is None
    result = ask(ONE_LOT,state=state,use_llm=True,config=config)
    assert result['interpreter']=='compatible_llm'
    assert work(result)['unique']==590
    assert columns(result['result'])[1][0].expression=='590 + 590 − 590 = 590 톤'
    assert len(calls)==3
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *args,**kwargs: {'input_ids':[]})
    revise = ask('기준 처리량 250톤.',state=result,use_llm=True,config=config)
    assert revise['result']==result['result']
    assert revise['extraction']['interpreter']=='llm_rejected'
