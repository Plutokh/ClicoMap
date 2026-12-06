import json
from copy import deepcopy
from itertools import product

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.planning.shared_power import assess,connection_cost
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


RESOURCES={'regions':[{'name':'부산광역시 강서구','code':'26440'},{'name':'서울특별시 강서구','code':'11500'}]}
PREFIX='부산 강서구입니다. 항만 전기화와 차량 저공해 지원이 같은 전력 설비를 씁니다. '
OPEN=PREFIX+'전력 인입 용량을 넘지 않으면서 NOx를 가장 많이 줄이는 조합을 찾을 수 있나요?'
LIMIT='평일 낮 동시접속은 두 척으로 제한합니다.'
TARIFF=PREFIX+'여름 피크 요금이 오르면 예산 제약에서 최적안이 바뀌나요?'
EVIDENCE=PREFIX+'운영자 제출 자료로 실제 피크 부하를 어떻게 확인하죠?'
CAPACITY=PREFIX+'낮 시간과 야간에 각각 필요한 설비 용량을 보여주세요.'
CHANGE='낮 전력량 요금을 600원/kWh로 올리면요?'
DATA=('공동 인입 한도 1200kW, 운영일 1일, 추가 전력량요금 예산 65만원. 모든 접속은 구간 내내 같은 부하로 운영합니다. '
      '낮: 기존 부하 500kW, 운영시간 4시간, 전력량 단가 200원/kWh, 선박 최대 3척, 척당 최대 부하 300kW, '
      '척당 직접 NOx 10kg, 차량 최대 4대, 대당 최대 부하 100kW, 대당 직접 NOx 2kg. '
      '야간: 기존 부하 400kW, 운영시간 4시간, 전력량 단가 100원/kWh, 선박 최대 2척, 척당 최대 부하 350kW, '
      '척당 직접 NOx 9kg, 차량 최대 4대, 대당 최대 부하 80kW, 대당 직접 NOx 2kg.')


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for text in turns:
        state=send(state,text,**kwargs)
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize(('question','message'),[(OPEN,'시간대별 기존 부하'),(TARIFF,'변경 단가(원/kWh)'),
                                                 (EVIDENCE,'운영자의 같은 시각 계측값'),(CAPACITY,'낮에 필요한 전력 정보')])
def test_original_questions_keep_harbor_and_vehicle_in_one_assessment(question,message):
    state=send(None,question)
    assert state['route']=='shared_power' and state['fields']['region']=='26440'
    assert message in state['messages'][-1]['content'] and not state['result']


def test_reference_and_increased_price_match_independent_integer_enumeration():
    old=run(OPEN,LIMIT,DATA)
    assert old['fields']['day:ship_cap']==2 and 'night:ship_cap' not in old['fields']
    pending=send(old,TARIFF)
    assert set(work(pending)['plans'])=={'reference'} and '변경 단가' in work(pending)['questions'][0]
    state=send(pending,CHANGE)
    reference,changed=work(state)['plans'].values()
    assert (reference['reduction'],reference['cost'])==(32,632000)
    assert (changed['reduction'],changed['cost'],changed['original_repriced'])==(22,552000,1272000)
    assert reference['peaks']=={'day':900,'night':1180}
    assert changed['peaks']=={'day':600,'night':1180}
    assert {slot:row['requested'] for slot,row in work(state)['slots'].items()}=={'day':1500,'night':1420}
    for rate,outcome in ((200,reference),(600,changed)):
        candidates=[]
        for a,b,c,d in product(range(3),range(5),range(3),range(5)):
            if 500+300*a+100*b>1200 or 400+350*c+80*d>1200:
                continue
            cost=(1200*a+400*b)*rate+(1400*c+320*d)*100
            if cost<=650000:
                candidates.append((10*a+2*b+9*c+2*d,-cost))
        assert (outcome['reduction'],-outcome['cost'])==max(candidates)
    inp,steps,values=('\n'.join(row.expression for row in col) for col in record(state['result']))
    assert '동시접속 최대 2척' in inp and '400kWh(100×4)' in inp
    assert '500 + 0 × 300 + 1 × 100 = 600 kW ≤ 1,200kW' in steps
    assert '400 + 2 × 350 + 1 × 80 = 1,180 kW ≤ 1,200kW' in steps
    assert '240,000 + 312,000 = 552,000 원 ≤ 650,000원' in steps
    assert '1,272,000원' in values and 'NOx 22kg' in values
    old_steps='\n'.join(r.expression for r in record(state['result'],power_case='reference')[1])
    assert '500 + 1 × 300 + 1 × 100 = 900 kW' in old_steps


def test_demand_charge_evidence_and_day_night_focus_do_not_change_entered_energy_price():
    state=run(OPEN,LIMIT,DATA,CHANGE,EVIDENCE,CAPACITY)
    assert state['fields']['intent']=='capacity'
    assert '낮 **600kW**, 야간 **1,180kW**' in state['messages'][-1]['content']
    state=send(state,'최대수요 요금도 계산해 주세요.')
    assert set(work(state)['plans'])=={'reference'}
    assert '원/kW 요금' in state['clarification']['prompt']
    again=send(state,'낮 변경 단가 550원/kWh로 계산해 주세요.')
    assert 'changed' in work(again)['plans'] and again['fields']['day:changed']==550


def test_peak_kw_does_not_entail_energy_and_power_only_results_are_available():
    data=DATA.replace('모든 접속은 구간 내내 같은 부하로 운영합니다. ','')
    state=run(OPEN,LIMIT,data,CAPACITY)
    assert not work(state)['plans'] and [row['spare'] for row in work(state)['slots'].values()]==[700,800]
    assert '예산' not in (state['clarification'] or {}).get('prompt','')
    state=send(state,'모든 접속은 구간 내내 같은 부하로 운영합니다.')
    assert work(state)['plans']['reference']['reduction']==32
    changed=send(state,'낮: 선박 척당 에너지 800kWh.')
    assert work(changed)['plans']['reference']['lines']['day:ship']['energy']==800
    bad=send(changed,'낮: 선박 척당 에너지 1300kWh.')
    assert bad['fields']==changed['fields'] and bad['result'] is None


def test_technical_boundaries_reject_wrong_units_and_exclude_overloaded_or_divided_feeders():
    state=run(OPEN,LIMIT,DATA)
    bad=send(state,'공동 인입 한도 1500kVA로 바꿔 주세요.')
    assert bad['fields']==state['fields'] and '역률' in bad['clarification']['prompt']
    overload=send(state,'공동 인입 한도 0.4MW로 바꿔 주세요.')
    assert work(overload)['overloaded']==['낮'] and not work(overload)['plans']
    separate=send(state,'이들은 서로 다른 수전점입니다.')
    assert not separate['result'] and '별도로' in separate['clarification']['prompt']
    overlap=send(state,'낮과 야간은 서로 겹칩니다.')
    assert not work(overlap)['plans'] and '두 번' in overlap['clarification']['prompt']
    repeated=send(state,'운영일 2일, 예산 130만원으로 바꿔 주세요.')
    assert work(repeated)['plans']['reference']['reduction']==64


def test_entered_source_and_original_result_are_replayable(monkeypatch):
    omit=False

    def response(prompt,payload,schema,**kwargs):
        rows=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in rows)
        return {'input_ids':[row['id'] for row in (rows[:-1] if omit else rows)]}

    monkeypatch.setattr(provider,'request_json',response)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    options=dict(use_llm=True,config=config)
    state=run(OPEN,LIMIT,DATA,CHANGE,'낮 부하 근거: 운영자 15분 기록.',**options)
    assert applied_ai_inputs(state)==1
    result=state['result']
    source=next(row for row in result['inputs'] if row['label']=='낮 기존 부하')
    assert '원문 미검증' in source['basis'] and '15분' in source['source']
    bundle=exports(result)
    assert '동시 요청 용량' in bundle['csv'].decode('utf-8-sig') and '부산항만공사' in bundle['html']
    validate_result(json.loads(bundle['json']))
    tampered=deepcopy(result)
    tampered['document']['work']['plans']['reference']['cost']=1
    with pytest.raises(ValueError):
        validate_result(tampered)
    omit=True
    refused=send(state,'낮 변경 단가 700원/kWh.',**options)
    assert refused['extraction']['interpreter']=='llm_rejected' and refused['fields']==state['fields'] and not refused['result']


def test_free_slots_and_per_connection_cost_rounding():
    state=run(OPEN,LIMIT,DATA)
    fields={**state['fields'],'budget':0,'day:tariff':0,'night:tariff':0}
    zero=assess(fields)['plans']['reference']
    assert zero['cost']==0 and zero['reduction']>0
    assert connection_cost(1,0.25,0,2)==1
