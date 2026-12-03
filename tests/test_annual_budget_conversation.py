import itertools
import json
from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.annual_budget import DIAGNOSIS, EVIDENCE, SUMMARY, TIMELINE
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


REGIONS={'regions':[{'name':'경기도 안산시 상록구','code':'41271'}, {'name':'경기도 안산시 단원구','code':'41273'}]}
PREFIX='경기 안산시입니다. 한 해 예산에서 차량·세탁소·공장 지원을 나눕니다. '
OPEN=PREFIX+'초기비 예산과 연간 운영비 한도를 동시에 지키는 계획을 세울 수 있나요?'
LIMIT='운영비 한도는 매년 8천만원입니다.'
DELAY=PREFIX+'두 곳의 공장 설비가 늦어질 경우 1년 내 최소 목표가 무너지나요?'
DATA=PREFIX+'세 분야에 어떤 공개 단가와 어떤 현장 가정이 쓰였는지 구분해주세요.'
WHY=PREFIX+'목표 초과안이 없으면 어떤 조건이 가장 크게 막는지 보여주세요.'
FRAME='시비 기준, 초기비 예산 3억원, 첫해 실제 운영비, 평가 시작 2027년 1월, 첫해 NOx 목표 1.7톤.'
FIRST=('차량 A: 최대 2대, 초기비 6천만원, 연간 운영비 1800만원, 가동 시작 1개월차, 연간 NOx 감축 400kg, 연간 VOC 감축 10kg; '
       '세탁소 B: 최대 1곳, 초기비 4천만원, 연간 운영비 1200만원, 가동 시작 1개월차, 연간 NOx 감축 0kg, 연간 VOC 감축 300kg.')
SECOND=('공장 C: 최대 1곳, 초기비 1억원, 연간 운영비 4200만원, 가동 시작 2개월차, 효과 지연 1개월, 연간 NOx 감축 1200kg, 연간 VOC 감축 60kg; '
        '공장 D: 최대 1곳, 초기비 1.2억원, 연간 운영비 3천만원, 가동 시작 1개월차, 연간 NOx 감축 960kg, 연간 VOC 감축 60kg.')
SHIFT='공장 C와 공장 D를 각각 5개월 지연.'
FULL='정상 가동 12개월 운영비 기준으로 바꿔주세요.'
RESET='지연 가정 해제.'
STANDARD=(OPEN,LIMIT,FRAME,FIRST,SECOND)
VARIANT=(*STANDARD,DELAY,SHIFT)


def send(state,text,**opts):
    return respond(state,text,REGIONS,today='2026-11-18',**opts)


def run(*turns,**opts):
    state=None
    for text in turns:
        state=send(state,text,**opts)
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize(('prompt','fragment'),[
    (OPEN,'후보별 초기비와 운영비를'),(DELAY,'늦어지는 후보'),(DATA,'개별 설치 단가'),(WHY,'최소 감축 목표'),
])
def test_corpus_routes_without_citywide_observation_claim(prompt,fragment):
    state=send(None,prompt)
    assert state['route']=='annual_budget'
    assert state['fields']['region']=='city:경기도 안산시'
    assert fragment in state['messages'][-1]['content']


def test_separate_limit_survives_citywide_opening_and_does_not_guess_basis():
    state=run(OPEN,LIMIT)
    assert state['fields']['opex_limit']==80_000_000
    assert not state['result'] and 'basis' not in state['fields']
    assert '정상 가동 12개월' in state['clarification']['prompt']


def test_delay_times_two_physical_ledgers_and_capex_diagnosis():
    state=run(*VARIANT,WHY)
    w=work(state)
    expected={
        'reference':(True,220_000_000,68_500_000,1960),
        'held':(False,220_000_000,38_500_000,1060),
        'delayed':(False,280_000_000,56_500_000,1460),
    }
    assert list(w['plans'])==list(expected)
    for key,entry in w['plans'].items():
        p=entry['chosen']
        reached,capex,opex,effect=expected[key]
        assert (entry['reached'],p['capex'],p['actual12']/12)==(reached,capex,opex)
        assert p['totals']['NOx']==pytest.approx(effect)
        assert len(p['monthly']['NOx'])==12
        assert sum(p['monthly']['NOx'])==pytest.approx(p['totals']['NOx'])
    assert list(w['plans']['held']['chosen']['selected'])==['factory:C','factory:D']
    assert w['diagnosis']['capex']['capex']==340_000_000 and w['diagnosis']['opex'] is None
    assert w['diagnosis']['schedule']['totals']['NOx']==1960
    assert '목표 미달' in state['result']['summary']
    cols=[[row.expression for row in col] for col in record(state['result'],annual_case='held')]
    assert any('1,200 × 5 ÷ 12 × 1 = 500 kg' in value for value in cols[1])
    assert any('38,500,000 원 ≤ 80,000,000원' in value for value in cols[1])
    assert '1,060kg / 목표 1,700kg · 미달' in cols[2]


def test_continuing_cost_basis_can_require_joint_relaxation_against_exhaustive_search():
    state=run(*VARIANT,FULL,WHY)
    w=work(state)
    schedule=w['schedules']['delayed']
    alternatives=[]
    for values in itertools.product(*(range(row['capacity']+1) for row in schedule)):
        capex=sum(q*row['capex'] for q,row in zip(values,schedule,strict=True))
        op=sum(q*row['cap12'] for q,row in zip(values,schedule,strict=True))
        mass=sum(q*row['effect']['NOx'] for q,row in zip(values,schedule,strict=True))
        alternatives.append((capex,op,mass))
    best=max(mass for capex,op,mass in alternatives if capex<=300_000_000 and op<=80_000_000*12)
    current=w['plans']['delayed']['chosen']
    assert best==current['totals']['NOx']
    assert best==pytest.approx(1360)
    assert current['cap12']/12<=80_000_000
    # No cost relaxation alone can satisfy the joint capex and full-year operating burden.
    assert not any(op<=80_000_000*12 and mass>=1700 for _,op,mass in alternatives)
    assert not any(capex<=300_000_000 and mass>=1700 for capex,_,mass in alternatives)
    assert w['diagnosis']['capex'] is None and w['diagnosis']['opex'] is None
    assert w['diagnosis']['joint_cost']['cap12']/12==108_000_000
    second='\n'.join(row.expression for row in record(state['result'])[1])
    assert '66,000,000 원 ≤ 80,000,000원' in second
    assert '÷ 12 = 53,500,000 원' in second


def test_pending_count_keeps_baseline_and_clear_returns_to_reference():
    baseline=run(*STANDARD)
    assert list(work(baseline)['plans'])==['reference']
    assert 'candidate:factory:C:delay' not in baseline['fields']
    awaiting=send(send(baseline,DELAY),'공장 C: 지연 5개월.')
    assert work(awaiting)['case']=='reference'
    assert '지연된 공장 후보' in awaiting['clarification']['prompt']
    validate_result(awaiting['result'])
    later=send(awaiting,'공장 D: 지연 5개월.')
    assert work(later)['case']=='delayed'
    restored=send(later,RESET)
    assert work(restored)['case']=='reference' and 'delay_count' not in restored['fields']


def test_domestic_references_do_not_fill_values_or_convert_voc():
    state=run(*STANDARD,DATA)
    result=state['result']
    assert len(result['document']['source_snapshot']['sources'])==4
    assert all(row['구분']=='사용자 시나리오' for row in result['tables'][EVIDENCE])
    assert not any('PM2.5' in row['label'] for row in result['metrics'])
    additional=send(state,'첫해 PM2.5 목표 20kg.')
    plan=work(additional)['plans']['reference']
    assert not plan['reached'] and {row['id'] for row in plan['excluded']}=={'car:A','laundry:B','factory:C','factory:D'}


def test_voc_goal_and_explicit_priority_keep_nox_target():
    baseline=run(*STANDARD)
    joint=send(baseline,'첫해 VOC 목표 400kg.')
    assert not work(joint)['plans']['reference']['reached']
    assert '미달' in joint['result']['tables'][SUMMARY][0]['VOC 목표 판정']
    diagnosed=send(joint,'가장 크게 막는 조건이 무엇인가요?')
    assert work(diagnosed)['diagnosis']['capex'] is None
    assert work(diagnosed)['diagnosis']['opex']['cap12']/12==80_500_000
    ranked=send(send(baseline,'운영비 한도 1억원.'),'VOC를 최대화해주세요.')
    assert work(ranked)['primary']=='VOC' and work(ranked)['targets']=={'NOx':1700}
    assert work(ranked)['plans']['reference']['chosen']['selected']['laundry:B']==1


def test_reporting_and_rejected_provider_edit_leave_the_prior_input_unchanged(monkeypatch):
    omit=False

    def request(prompt,payload,schema,**opts):
        inputs=payload['source_inputs']
        assert all(row['quote'] in payload['question'] for row in inputs)
        return dict(input_ids=[row['id'] for row in (inputs[:-1] if omit else inputs)])

    monkeypatch.setattr(provider,'request_json',request)
    cfg=provider.Connection('https://api.groq.com/openai/v1','mock','key')
    opts=dict(use_llm=True,config=cfg)
    state=run(*VARIANT,WHY,**opts)
    assert applied_ai_inputs(state)==2
    by_type=exports(state['result'])
    assert TIMELINE in by_type['csv'].decode('utf-8-sig') and DIAGNOSIS in by_type['html']
    validate_result(json.loads(by_type['json']))
    corrupt=deepcopy(state['result'])
    corrupt['tables'][SUMMARY][0]['초기비(원)']=1
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(corrupt)
    omit=True
    rejected=send(state,FULL,**opts)
    assert rejected['extraction']['interpreter']=='llm_rejected' and rejected['fields']==state['fields']
