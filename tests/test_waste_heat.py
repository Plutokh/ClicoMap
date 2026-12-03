"""Verify aligned heat demand, boiler displacement, and separate cashflows."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.field_costs import capital_recovery_factor
from clicomap.planning.waste_heat import ANNUAL, BAEMI, SURPLUS, USABLE
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import FORMULA_READINGS, METHODS, method_for
from clicomap.reporting.waste_heat import summary_columns


REGIONS = [{'name':'충청남도 아산시','code':'44200'},{'name':'충청남도 천안시 동남구','code':'44131'}]
INTRO = '충남 아산시입니다. 소각 폐열을 인근 공공 수영장에 공급하는 시설의 실효성을 보고 싶습니다. '
SUMMER = INTRO+'기존 가스보일러 유지와 폐열 연계 중 열수요가 적은 여름에는 어느 쪽이 유리한가요?'
CLOSED = '수영장은 매주 월요일 쉬어요.'
INVEST = '열배관 손실률이 10%에서 20%로 늘면 시설 투자 판단이 달라지나요?'
LEDGER = '소각장 열 생산량과 수영장 사용량을 같은 날 자료로 비교할 수 있나요?'
SALES = '열을 팔아 들어오는 돈과 실제 LNG 소비가 준 금액을 나눠서 보여주세요.'
HEAT = ('평가기간 2026-07-01부터 2026-07-14까지. 하루 공급 가능 폐열 5MWh/일. '
        '개관일 하루 열수요 5MWh/일, 휴관일 하루 유지 열수요 1MWh/일.')
BOILER = '보일러 효율 90%, 기준 배관 열손실률 10%.'
BILL = 'LNG 연료 사용단가 90원/kWh, 수요처 인도열 판매단가 45,000원/MWh.'
CAPITAL = ('평가기간 연계 고정운영비 100만원, 인도열당 변동운영비 10,000원/MWh, '
           '폐열 연계 초기투자비 4,600만원, 설비 평가수명 20년, 실질 할인율 5%.')


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='waste_heat'
        if state.get('result'):
            validate_result(json.loads(json.dumps(state['result'],ensure_ascii=False)))
    return state


def work(state):
    return state['result']['document']['work']


def test_sum_daily_min_respects_closed_maintenance_and_lng_efficiency():
    initial = ask(SUMMER,CLOSED,HEAT,BOILER)
    assert initial['fields']['place']['name']=='충청남도 아산시' and initial['fields']['closed_weekdays']==[0]
    assert initial['fields']['focus']=='operating'
    assert work(initial)['base']['potential']==56 and 'fuel_saved' not in work(initial)['base']
    ready = ask(USABLE,state=initial)
    base = work(ready)['base']
    assert work(ready)['paired']==14 and base['demand']==62 and base['limited_days']==2
    assert base['delivery']==56 and base['gas_heat']==6 and base['fuel_saved']==pytest.approx(56/.9)
    applied,eq,result = summary_columns(ready['result'],build(ready['result']))
    assert [x.label for x in applied]==[x.label for x in eq]==[x.label for x in result]
    assert '12 × min(5 × 0.9, 5) + 2 × min(5 × 0.9, 1) = 56 MWh'==eq[0].expression
    assert result[1].expression=='62.2222 MWh'
    extra = ask('2026-07-08도 추가 휴관입니다.',state=ready)
    assert work(extra)['base']['delivery']==52.5
    assert ready['fields']['open_demand']==extra['fields']['open_demand']
    method=method_for(ready['result'])
    assert len(METHODS[method].stages)==len(FORMULA_READINGS[method])==3


def test_sensitivity_distinguishes_sales_gas_avoided_and_joint_net():
    stage = ask(SUMMER,BAEMI,HEAT,BOILER,USABLE,SALES,BILL,INVEST,CAPITAL,SURPLUS)
    current = work(stage)['base']
    assert 'annual_net' not in current and stage['pending_recheck']['keys']==['repeat_annual']
    assert current['sales']==2520000 and current['gas_saving']==pytest.approx(5600000)
    assert current['resource_saving']==pytest.approx(4040000)
    assert current['buyer_delta']==pytest.approx(3.08e6) and current['supplier_delta']==pytest.approx(.96e6)
    ready = ask(ANNUAL,state=stage)
    data = work(ready)
    charge=46e6*capital_recovery_factor(20,.05)
    assert data['base']['annual_net']==pytest.approx(4040000-charge)
    assert data['alt']['annual_net']==pytest.approx(3500000-charge)
    assert data['base']['annual_net']>0>data['alt']['annual_net']
    assert data['changes']['annual_net']==pytest.approx(-540000)
    assert '공급자 열 판매수입' in exports(ready['result'])['html']
    cashflow = ask(SALES,state=ready)
    _,equations,_ = summary_columns(cashflow['result'],build(cashflow['result']))
    assert equations[1].expression=='(56 ÷ 0.9) × 90,000 = 5,600,000 원'
    operating = ask('여름 운영비를 비교해줘.',state=ready)
    assert '폐열 연계가 저렴합니다' in operating['result']['summary']
    more = ask('열원 송출당 기회비용 3,000원/MWh.',state=ready)
    assert not more['fields'].get('surplus')
    assert work(more)['base']['opex']==pytest.approx(current['opex']+56/.9*3000)
    assert '기존 발전·판매에 영향 없음' not in more.get('pending_recheck',{}).get('keys',[])


def test_dated_records_pair_exactly_and_public_steam_isolation():
    first = ask(INTRO+LEDGER)
    assert work(first)['paired']==0 and first['result']['document']['scope_pending']
    published = first['result']['tables']['아산 소각장 전체 공표량 · 수영장 계산 미사용']
    assert published[-1]=={'연도':2020,'생산 (톤/년)':256138,'자체사용 (톤/년)':98826,'판매 (톤/년)':87400,'잉여 (톤/년)':69912}
    a = ask('2026-07-01부터 2026-07-03까지. 2026-07-01 소각장 공급 가능 폐열 10MWh, 수영장 열수요 4MWh. '
            '2026-07-02 수영장 열수요 7MWh. 2026-07-03 소각장 공급 가능 폐열 2MWh, 수영장 열수요 5MWh.',state=first)
    w = work(a)
    assert w['expected']==3 and w['paired']==2 and not w['complete']
    assert w['paired_supply']==12 and w['paired_demand']==9
    b = ask('2026-07-02 계량 소각장 공급 가능 폐열 1MWh.',BOILER,USABLE,state=a)
    assert work(b)['complete'] and work(b)['base']['delivery']==pytest.approx(6.7)
    assert work(b)['base']['delivery']<(10+1+2)*.9
    adjusted = ask('2026-07-02 수영장 열수요 2MWh.',state=b)
    assert adjusted['fields']['observations']['2026-07-02']=={'supply':1,'demand':2}
    assert work(adjusted)['paired_demand']==11
    scenario = ask(SUMMER,CLOSED,HEAT,BOILER,USABLE)
    verified_boundary = ask(LEDGER,state=scenario)
    assert verified_boundary['result']['document']['scope_pending'] and not verified_boundary['result']['metrics']
    assert '날짜별 공급·수요 계량' not in verified_boundary['result']['tables']
    assert work(ask('이번에는 열량만 다시 보여줘.',state=verified_boundary))['base']['delivery']==56


def test_checklist_and_factor_units_can_recover_a_single_incomplete_input():
    start = ask(SUMMER,CLOSED,HEAT,BOILER,USABLE)
    row = to_question(checklist(start,REGIONS),{'pm25':.0004})
    detail = ask(row,'기존 LNG NOx 배출계수 0.2g/kWh, SOx 배출계수 8g/MWh.',state=start)
    emissions = work(detail)['base']['gas_emissions']
    assert emissions==pytest.approx({'PM2.5':56/.9*.0004,'NOx':56/.9*.2,'SOx':56/.9*.008})
    paused = ask('비용은 빼고 열량만 알려줘. 온도 조건을 못 맞춥니다.',state=detail)
    assert 'gas_emissions' not in work(paused)['base'] and work(paused)['base']['potential']==56
    assert paused['pending_recheck']['keys']==['usable']
    assert '기존 발전' in ' '.join(start['result']['limitations'])


def test_bad_provider_result_holds_prior_calculation(monkeypatch):
    from clicomap.assistant import provider

    current = ask(SUMMER,CLOSED,HEAT,BOILER,USABLE)

    def input_ids(_instructions,payload,_schema,**_kwargs):
        assert {'focus','loss','alt_loss'}=={row['key'] for row in payload['source_inputs']}
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',input_ids)
    accepted = ask(INVEST,state=current,use_llm=True,config=object())
    assert accepted['extraction']['interpreter']=='compatible_llm'
    assert work(accepted)['alt']['delivery']==50
    monkeypatch.setattr(provider,'request_json',lambda *_a,**_k:{'input_ids':[]})
    rejected = ask('비교 배관 열손실률 30%.',state=accepted,use_llm=True,config=object())
    assert rejected['extraction']['interpreter']=='llm_rejected'
    assert rejected['fields']==accepted['fields'] and rejected['result']==accepted['result']
