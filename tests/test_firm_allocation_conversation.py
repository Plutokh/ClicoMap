import json
from copy import deepcopy
from itertools import product

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports


RESOURCES={'regions':[{'name':'경상남도 함안군','code':'48730'}]}
PREFIX='경남 함안군입니다. 주물공장 설비 지원에서 중소 사업장 보호 조건을 넣습니다. '
OPEN=PREFIX+'사업비의 40% 이상을 소규모 업체에 써야 할 때 가능한 안을 비교해주세요.'
CAP='한 업체에 지원금이 몰리지 않게 최대 2억원으로 제한합니다.'
SWITCH=PREFIX+'NOx 대신 PM2.5를 우선해도 형평 조건을 지키는 조합이 있나요?'
NORMAL=PREFIX+'서로 다른 공장의 측정 단위와 운영기간을 어떻게 통일하나요?'
REVIEW=PREFIX+'포기한 목표와 달성한 목표를 각각 표시해주세요.'
FIRST=('공공지원금 기준 예산 5억원, 실제 집행액의 40% 이상, 평가 기간 1년; '
       '업체 A사 집진: 소규모, 지원금 1.2억원, 가동 1000시간, NOx 감축 1200g/h, PM2.5 감축 100g/h; '
       '업체 A사 제어: 지원금 1억원, NOx 감축 1.1톤, PM2.5 감축 80kg; '
       '업체 B사 교체: 소규모, 지원금 1.1억원, 가동 250일, NOx 감축 200kg, PM2.5 감축 0.4kg/일')
SECOND=('업체 C사 개선: 일반, 지원금 2억원, NOx 감축 1600kg, PM2.5 감축 20kg; '
        '업체 D사 필터: 일반, 지원금 1.8억원, NOx 감축 100kg, PM2.5 감축 250kg; '
        '업체 E사 정비: 소규모, 지원금 1.25억원, NOx 감축 200kg, PM2.5 감축 260kg')
GOALS='NOx 최소 2500kg, PM2.5 목표 350kg.'
REQUIRE='두 목표를 모두 반드시 달성해야 해요.'


def send(state,text,**kwargs):
    return respond(state,text,RESOURCES,today='2026-11-18',**kwargs)


def run(*turns,**kwargs):
    state=None
    for text in turns:
        state=send(state,text,**kwargs)
    return state


def work(state):
    return state['result']['document']['work']


@pytest.mark.parametrize(('question','expected'),[(OPEN,'총예산에 적용'),(SWITCH,'PM2.5 우선안'),(NORMAL,'가동시간을 곱'),(REVIEW,'목표량을 각각')])
def test_original_foundry_dialogue_keeps_context(question,expected):
    state=send(None,question)
    assert state['route']=='firm_allocation' and state['fields']['region']=='48730'
    assert expected in state['messages'][-1]['content'] and not state['result']


def test_priority_options_and_joint_target_match_exhaustive_binary_candidates():
    state=run(OPEN,CAP,FIRST,SECOND,GOALS)
    w=work(state)
    assert w['plans']['NOx']['totals']=={'NOx':3000,'PM2.5':220}
    assert w['plans']['PM2.5']['totals']=={'NOx':500,'PM2.5':610}
    assert w['plans']['joint']['totals']=={'NOx':2900,'PM2.5':360}
    assert w['plans']['joint']['spent']==425000000
    variants=[]
    for selection in product((0,1),repeat=len(w['rows'])):
        arm=[row for row,pick in zip(w['rows'],selection,strict=True) if pick]
        if not arm:
            continue
        cost=sum(row['cost'] for row in arm)
        small=sum(row['cost'] for row in arm if row['group']=='small')
        if cost>500000000 or small*5<cost*2:
            continue
        if any(sum(row['support'] for row in arm if row['firm']==firm)>200000000 for firm in {row['firm'] for row in arm}):
            continue
        variants.append((cost,{s:sum(row['effects'][s]['kg'] for row in arm) for s in ('NOx','PM2.5')}))
    for s in ('NOx','PM2.5'):
        plan=w['plans'][s]
        assert (plan['totals'][s],-plan['spent'])==max((amount[s],-cost) for cost,amount in variants)
    assert w['plans']['joint']['spent']==min(cost for cost,amount in variants if amount['NOx']>=2500 and amount['PM2.5']>=350)
    assert w['plans']['NOx']['status']=={'NOx':True,'PM2.5':False}
    assert w['plans']['PM2.5']['status']=={'NOx':False,'PM2.5':True}
    assert w['plans']['joint']['status']=={'NOx':True,'PM2.5':True}


def test_firm_cap_is_for_combined_grants_not_largest_project():
    capped=run(OPEN,CAP,FIRST,SECOND)
    uncapped=run(OPEN,FIRST,SECOND)
    with_cap=work(capped)['plans']['NOx']
    without=work(uncapped)['plans']['NOx']
    assert with_cap['totals']['NOx']==3000 and without['totals']['NOx']==3900
    assert without['paid']['A사']==220000000 and with_cap['paid']['A사']==120000000
    gross=send(capped,'총사업비 기준 예산 7억원으로 바꿔주세요.')
    assert gross['fields']['scope']=='project' and not gross['result']
    assert '총사업비' in gross['clarification']['prompt']


def test_protection_denominator_changes_minimum_and_never_returns_empty_success():
    state=run(OPEN,CAP,FIRST,SECOND,'실제 집행액의 55% 이상으로 바꿔주세요.')
    actual=work(state)['plans']['NOx']
    assert actual['share']>=55
    fixed=send(state,'총예산의 55% 이상으로 바꿔주세요.')
    plan=work(fixed)['plans']['NOx']
    assert plan['denominator']==500000000 and plan['small']>=275000000
    assert plan['totals']['NOx']!=actual['totals']['NOx']
    excluded=send(fixed,'총예산의 100% 이상으로 바꿔주세요.')
    assert work(excluded)['plans']['NOx'] is None and '충족하는 지원 조합이 없습니다' in excluded['result']['summary']


def test_goal_review_does_not_invent_targets_and_hard_mode_distinguishes_feasibility():
    state=run(OPEN,CAP,FIRST,SECOND,SWITCH,REVIEW)
    assert work(state)['primary']=='PM2.5' and '목표 미입력' in str(state['result']['tables']['목표 달성 판정'])
    assert '목표량을 각각' in state['clarification']['prompt']
    state=send(send(state,GOALS),REQUIRE)
    assert work(state)['primary']=='joint' and '달성 NOx, PM2.5' in state['result']['summary']
    impossible=send(state,'PM2.5 목표 650kg으로 바꿔주세요.')
    assert work(impossible)['plans']['joint'] is None
    assert '두 감축 목표를 함께 달성할 조합이 없습니다' in impossible['result']['summary']
    _,steps,out=('\n'.join(row.expression for row in column) for column in record(impossible['result']))
    assert '610 kg < 650 kg' in steps and '610kg / 목표 650kg · 미달' in out


def test_different_operating_durations_and_first_record_equations():
    state=run(OPEN,CAP,FIRST,SECOND,NORMAL,GOALS)
    rows={row['id']:row for row in work(state)['rows']}
    assert rows['A사:집진']['effects']['NOx']['kg']==1200
    assert rows['B사:교체']['effects']['PM2.5']['kg']==100
    inp,steps,out=('\n'.join(row.expression for row in column) for column in record(state['result'],firm_case='NOx'))
    assert '1,200g/시간 · 1,000시간' in inp and '1,200 × 0.001 × 1,000 = 1,200 kg' in steps
    assert '230,000,000원' in out and '350kg · 미달' in out
    assert '200,000,000 원 ≤ 200,000,000원' in steps
    period=send(state,'평가 기간 2년으로 바꿔주세요.')
    assert not period['result'] and 'target:NOx' not in period['fields']


def test_reports_are_replayable_and_partial_provider_response_preserves_original_fields(monkeypatch):
    omit=False

    def request(prompt,data,schema,**kwargs):
        inputs=data['source_inputs']
        assert all(row['quote'] in data['question'] for row in inputs)
        return {'input_ids':[row['id'] for row in (inputs[:-1] if omit else inputs)]}

    monkeypatch.setattr(provider,'request_json',request)
    config=provider.Connection('https://api.groq.com/openai/v1','test-model','test-key')
    opts=dict(use_llm=True,config=config)
    valid=run(OPEN,CAP,FIRST,SECOND,GOALS,**opts)
    assert applied_ai_inputs(valid)==2
    result=valid['result']
    bundle=exports(result)
    assert '공장별 단위 환산' in bundle['csv'].decode('utf-8-sig') and '함안군의회' in bundle['html']
    validate_result(json.loads(bundle['json']))
    wrong=deepcopy(result)
    wrong['document']['work']['plans']['NOx']['spent']=1
    with pytest.raises(ValueError):
        validate_result(wrong)
    omit=True
    blocked=send(valid,'업체별 상한 3억원.',**opts)
    assert blocked['extraction']['interpreter']=='llm_rejected' and blocked['fields']==valid['fields']
