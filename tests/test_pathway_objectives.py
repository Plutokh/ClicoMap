import pytest
from pathway_support import request
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_conversation import calculate,try_respond


def test_two_species_targets_and_nominal_min_cost_share_deadline():
    r=request()
    changed,_=edit_request(r,'2027년 말까지 NOx 누적 최소 100kg, PM2.5 누적 최소 0.01톤을 명목 최소비용으로 달성해줘')
    assert changed['mode']=='min_cost' and changed['discount_rate']==0
    assert changed['targets']==[dict(month=11,species='NOx',minimum_kg=100.,kind='cumulative'),dict(month=11,species='PM2.5',minimum_kg=10.,kind='cumulative')]
    assert not r['targets'] and r['mode']=='max_reduction'


def test_present_value_reuses_pre_nominal_discount_or_verifies_an_explicit_rate(monkeypatch):
    from math import fsum
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.reporting.calculation_record import build

    def verify(_prompt,payload,_schema,**kwargs):
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr('clicomap.assistant.provider.request_json',verify)
    options=dict(use_llm=True,config=object(),today='2026-12-03')
    base=request(cost_scope='public_support',discount_rate=.06,
                 targets=[dict(month=23,species='NOx',minimum_kg=60.,kind='cumulative')])
    original=calculate(new_state(),base)
    nominal=respond(original,'목표는 그대로 두고 명목 공공지원금을 최소화해줘.',{},**options)
    assert nominal['result']['document']['request']['discount_rate']==0
    restored=respond(nominal,'감축 목표는 유지하고 지원금의 현재가치 기준으로 가장 적게 들게 바꿔줘.',{},**options)
    assert restored['result']['document']['request']['discount_rate']==.06
    current=respond(restored,'현재가치 공공지원금 최소화로 비교해줘. 연 할인율 3.5%를 적용해줘.',{},**options)
    result=current['result']
    doc=result['document']
    plan=doc['request']
    assert plan['mode']=='min_cost' and plan['discount_rate']==.035
    assert (plan['targets'],plan['budget_krw'],plan['policies'])==(base['targets'],base['budget_krw'],base['policies'])
    confirmed=calculation_source(current)['confirmed_inputs']
    assert any(row['label']=='연 할인율' and row['value']==.035 and row['quote']=='할인율 3.5%' for row in confirmed)
    given,steps,outputs=build(result)
    assert given[1].label==steps[1].label==outputs[1].label=='현재가치 공공지원금'
    assert '연 할인율 3.5%' in given[1].expression and '÷ (1 + 0.035)' in steps[1].expression
    assert doc['discounted_spend_krw']==pytest.approx(fsum(row['spend_krw']/1.035**(i/12) for i,row in enumerate(doc['monthly'])))


def test_present_value_without_a_previous_rate_requests_the_rate_and_keeps_the_goal(monkeypatch):
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source

    monkeypatch.setattr('clicomap.assistant.provider.request_json',
                        lambda _p,body,_s,**_k:{'input_ids':[row['id'] for row in body['source_inputs']]})
    opts=dict(use_llm=True,config=object(),today='2026-12-03')
    base=request(mode='min_cost',discount_rate=0.,targets=[dict(month=23,species='PM2.5',minimum_kg=5.,kind='cumulative')])
    phrase='현재가치 기준으로 바꿔줘.'
    state=calculate(new_state(),base)
    pending=respond(state,phrase,{},**opts)
    assert not pending['result'] and '연 할인율을 알려주세요' in pending['clarification']['prompt']
    assert pending['fields']['pathway_request']==base
    fixed=respond(pending,'3.5%',{},**opts)
    assert fixed['result']['document']['request']['discount_rate']==.035
    proof=calculation_source(fixed)['confirmed_inputs']
    assert any(row['label']=='연 할인율' and row['value']==.035 and row.get('scope_quote')=='3.5%' for row in proof)


def test_reading_comparison_criterion_and_displaying_one_pollutant_do_not_start_another_plan(monkeypatch):
    from clicomap.assistant.conversation import new_state, respond

    base=request(goal='NOx',cost_scope='public_support',
                 targets=[dict(month=23,species='PM2.5',minimum_kg=5.,kind='cumulative')])
    start=calculate(new_state(),base)
    def unexpected(*args,**kwargs):
        pytest.fail('Reading the result must not call calculate')

    monkeypatch.setattr('clicomap.assistant.pathway_conversation.calculate',unexpected)
    questions=[('NOx와 PM2.5 중 어느 쪽을 우선하고 있어? 비용 기준도 알려줘.', ('NOx 누적 직접 감축 최대화','공공지원금')),
               ('추천 순위는 그대로 두고 PM2.5 쪽 숫자만 보여줘.', ('PM2.5 누적 직접 감축량','kg'))]
    for wording,expected in questions:
        answer=respond(start,wording,{},today='2026-12-03')
        assert answer['result']==start['result'] and answer['extraction']['read_only']
        assert all(piece in answer['messages'][-1]['content'] for piece in expected)


def test_target_followup_recalculates_without_losing_other_constraints():
    state=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험'),request())
    s=try_respond(state,'2027년 12월 NOx 최소 100kg을 최소비용으로 달성해줘',{},today='2026-11-04')
    assert s['clarification']['choices'] and not s['result']
    s=try_respond(s,'기한까지 누적 감축 목표',{},today='2026-11-04')
    assert s['result']['document']['request']['mode']=='min_cost'
    assert s['result']['document']['targets'][0]['status']=='pass'
    assert '현재가치' in s['messages'][-1]['content']
    from clicomap.reporting.policy_pathways import exports
    assert '현재가치 지출' in exports(s['result'])['html']
    again=try_respond(s,'예산 내 PM2.5 감축 최대화',{},today='2026-11-04')
    assert again['result']['document']['request']['mode']=='max_reduction'
    assert again['result']['document']['request']['goal']=='PM2.5'
    assert again['result']['document']['request']['targets']==s['result']['document']['request']['targets']


@pytest.mark.parametrize('text',['2027년 12월 NOx 누적 최소 -1kg 최소비용','NOx와 PM2.5 감축 최대화',
    'NOx 최소비용','2027년 12월 NOx 누적 100kg 대신 200kg 목표',
    '2027년 12월 NOx 누적 100kg과 예산 1억원으로 최소비용',
    '2027년 12월 NOx 누적 100kg을 총 생애비용 최소로',
    'NOx 30% 목표를 달성하며 감축 최대화','NOx 누적 100kg을 최소 지원금으로'])
def test_ambiguous_objective_keeps_original_request(text):
    r=request()
    with pytest.raises(ValueError):edit_request(r,text)
    assert r==request()


def test_goal_result_starts_with_deadline_and_gap_instead_of_budget_chart():
    from streamlit.testing.v1 import AppTest
    app=AppTest.from_string('''
from pathway_support import request
from clicomap.assistant.conversation import new_state
from clicomap.assistant.pathway_conversation import calculate
from clicomap.dashboard.policy_pathway_workspace import render_result
r=request(mode='min_cost',targets=[dict(month=11,species='NOx',minimum_kg=100.,kind='cumulative')])
render_result(calculate(new_state(),r)['result'])
''').run(timeout=30)
    assert not app.exception and app.tabs[0].label=='목표 달성'
    assert app.metric[0].label=='현재가치 지출'
    row=app.dataframe[0].value.iloc[0]
    assert row['마감']=='2027-12' and row['상태']=='조건 충족' and row['부족kg']=='0.00'


@pytest.mark.parametrize(('text','expected'),[
    ('2년 동안 매년 NOx를 최소 100kg 줄이는 명목 최소비용 계획으로 바꿔줘.',
     [(11,'yearly',100.),(23,'yearly',100.)]),
    ('첫해와 둘째 해 각각 NOx 최소100kg을 달성해줘.', [(11,'yearly',100.),(23,'yearly',100.)]),
    ('첫해 질소산화물 최소 80kg, 둘째 해 NOx 최소 0.12톤을 달성해줘.', [(11,'yearly',80.),(23,'yearly',120.)]),
    ('평가기간 전체 NOx 누적 200kg과 둘째 해 최소 120kg을 둘 다 달성해줘.',
     [(23,'cumulative',200.),(23,'yearly',120.)]),
])
def test_project_year_questions_preserve_each_scope(text,expected):
    r=request(start='2027-04')
    edited,_=edit_request(r,text)
    assert edited['targets']==[dict(month=month,kind=kind,minimum_kg=kg,species='NOx') for month,kind,kg in expected]
    assert not r['targets'] and r['budget_krw']==edited['budget_krw']


@pytest.mark.parametrize('text', ['첫해 NOx 최대 100kg 감축','첫해 NOx 최소 80~100kg','첫해 NOx 최소 −5kg',
    '첫해 NOx 약 100kg 감축 예상','첫해 NOx 목표는 100kg을 넘지 않도록 해줘',
    '첫해 NOx 최소 100kg/년','2028년 첫해 NOx 최소 100kg','첫해 또는 둘째 해 NOx 최소 100kg',
    '3년 동안 매년 NOx 최소 100kg','첫해 NOx·PM2.5 최소 100kg','첫해 NOx 최소 100kg, 1년차 NOx 120kg 이상'])
def test_ambiguous_project_year_edits_do_not_change_request(text):
    r=request()
    with pytest.raises(ValueError):edit_request(r,text)
    assert r==request()


def test_partial_year_confirmation_reuses_pollutant_and_quantity():
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.pathway_year_targets import FULL_YEARS

    state=calculate(new_state(),request(30,start='2027-04'))
    asked=respond(state,'해마다 NOx 최소 100kg을 달성해줘.',{},today='2026-11-04')
    assert FULL_YEARS in asked['clarification']['choices'] and asked['result'] is None
    answered=respond(asked,FULL_YEARS,{},today='2026-11-04')
    assert [row['month'] for row in answered['result']['document']['targets']]==[11,23]
    assert answered['result']['document']['request']['months']==30
    changed=respond(answered,'둘째 해 목표는 110kg으로 바꿔줘.',{},today='2026-11-04')
    assert {row['month']:row['minimum_kg'] for row in changed['result']['document']['targets']}=={11:100.,23:110.}


def test_repeating_active_yearly_target_does_not_reuse_previous_ai_verdict(monkeypatch):
    from clicomap.assistant import source_selection
    from clicomap.assistant.conversation import new_state, respond

    def select(text,rows,instructions,config):
        selected.extend(rows)
        return rows

    selected=[]
    monkeypatch.setattr(source_selection,'select',select)
    state=calculate(new_state(),request())
    first=respond(state,'첫해 NOx 최소 100kg을 달성해줘.',{},use_llm=True,config=object(),today='2026-11-04')
    assert first['extraction']['interpreter']=='compatible_llm' and len(selected)==1
    same=respond(first,'첫해 목표는 그대로 100kg으로 해줘.',{},use_llm=True,config=object(),today='2026-11-04')
    assert same['result']['document']['targets']==first['result']['document']['targets']
    assert same['extraction']['interpreter']=='local' and len(selected)==1


def test_verified_goals_follow_only_the_matching_inputs_through_edits_and_confirmation(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.assistant.grounded_reply import applied_ai_inputs
    from clicomap.assistant.pathway_year_targets import FULL_YEARS

    received=[]
    def confirm(_prompt,payload,_schema,**_kwargs):
        rows=payload['source_inputs']
        received.append(rows)
        return {'input_ids':[row['id'] for row in rows]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options=dict(use_llm=True,config=object(),today='2026-11-04')
    opening=calculate(new_state(),request(30,start='2027-04'))
    first=respond(opening,'첫해 NOx 최소 80kg, 둘째 해 NOx 최소 120kg을 명목 최소비용으로 달성해줘.',{},**options)
    assert applied_ai_inputs(first)==3 and [row['value'] for row in received[-1]]==[80.,120.,'명목 전체 사업비 최소화']
    next_plan=respond(first,'둘째 해 목표를 130kg으로 바꿔줘.',{},**options)
    rows=[row for row in calculation_source(next_plan)['confirmed_inputs'] if row['label']!='비교 기준']
    assert [row['value'] for row in rows]==[80.,130.] and len(received[-1])==1
    assert rows[0]['source_revision']==first['revision'] and 'source_revision' not in rows[1]
    question='해마다 PM2.5 최소 5kg을 달성해줘.'
    pending=respond(next_plan,question,{},**options)
    assert not pending['result'] and applied_ai_inputs(pending)==0
    canceled=respond(pending,'변경 취소',{},**options)
    assert [row['value'] for row in calculation_source(canceled)['confirmed_inputs'] if row['label']!='비교 기준']==[80.,130.]
    done=respond(pending,FULL_YEARS,{},**options)
    rows=[row for row in calculation_source(done)['confirmed_inputs'] if row['label']!='비교 기준']
    preserved, new = rows[:2], rows[2:]
    assert [row['value'] for row in preserved]==[80.,130.]
    assert [row['source_revision'] for row in preserved]==[first['revision'],next_plan['revision']]
    assert len(new)==applied_ai_inputs(done)==3
    assert all(row['value']==5. and row['quote']==question and row['scope_quote']==FULL_YEARS for row in new)
    archive=calculation_source(done,first['result'],revision=first['revision'])
    assert [row['value'] for row in archive['confirmed_inputs']]==[80.,120.,'명목 전체 사업비 최소화']


def test_target_confirmation_can_bind_both_original_amount_and_later_period_to_result(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source

    monkeypatch.setattr(provider,'request_json',lambda _p,body,_s,**_k:{'input_ids':[row['id'] for row in body['source_inputs']]})
    options=dict(use_llm=True,config=object(),today='2026-11-04')
    first=calculate(new_state(),request())
    goal='2027년 12월 NOx 최소 100kg을 최소비용으로 달성해줘.'
    pending=respond(first,goal,{},**options)
    confirmation='기한까지 누적 감축 목표'
    done=respond(pending,confirmation,{},**options)
    record,mode=calculation_source(done)['confirmed_inputs']
    assert record['value']==100. and record['quote']==goal and record['scope_quote']==confirmation
    assert mode['label']=='비교 기준' and mode['quote']==goal and mode['scope_quote']==confirmation
    assert done['result']['document']['targets'][0]['kind']=='cumulative'


def test_same_number_with_new_year_specific_scope_uses_the_new_authored_proof(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source

    monkeypatch.setattr(provider,'request_json',lambda _p,body,_s,**_k:{'input_ids':[row['id'] for row in body['source_inputs']]})
    opts=dict(use_llm=True,config=object(),today='2026-12-03')
    opening='매년 NOx 최소 100kg을 달성해줘.'
    current=respond(calculate(new_state(),request()),opening,{},**opts)
    phrase='둘째 해 NOx 목표는 100kg으로 별도 적용해줘.'
    fixed=respond(current,phrase,{},**opts)
    rows=calculation_source(fixed)['confirmed_inputs']
    scopes={row['label']:row['quote'] for row in rows}
    assert len(scopes)==3 and next(quote for label,quote in scopes.items() if label.startswith('2년차'))==phrase
    assert next(quote for label,quote in scopes.items() if label.startswith('1년차'))==opening
    assert fixed['result']['document']['request']['provenance']['recurring_year_targets']['NOx']['months']==[11]


@pytest.mark.parametrize(('phrase','kind'),[
    ('2028년 12월까지 PM2.5 누적 최소 10kg도 목표에 추가해줘.','cumulative'),
    ('첫해 PM2.5 최소 10kg을 추가해줘.','yearly'),
    ('2028년 12월 PM2.5 당월 최소 1kg도 목표에 넣어줘.','monthly'),
])
def test_adding_a_floor_preserves_the_existing_optimization_priority(phrase,kind):
    from clicomap.reporting.calculation_record import build

    original,_=edit_request(request(),'예산 내 NOx 감축 최대화')
    changed,_=edit_request(original,phrase)
    assert (changed['goal'],changed['mode'])==('NOx','max_reduction')
    target,=changed['targets']
    assert (target['species'],target['kind'])==('PM2.5',kind)
    result=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 검증'),changed)['result']
    inputs,formulas,outputs=build(result)
    assert inputs[0].label==formulas[0].label==outputs[0].label
    assert 'NOx 누적 직접 감축 최대화' in inputs[0].expression


def test_a_comparison_change_and_new_floor_use_separate_authored_phrases(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import new_state, respond
    from clicomap.assistant.conversation_state import calculation_source
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    calls=[]
    def confirm(_prompt,payload,_schema,**_kwargs):
        rows=payload['source_inputs']
        calls.append(rows)
        return {'input_ids':[row['id'] for row in rows]}
    monkeypatch.setattr(provider,'request_json',confirm)
    opts=dict(use_llm=True,config=object(),today='2026-12-03')
    base=calculate(new_state(),request(cost_scope='public_support'))
    first=respond(base,'예산 내 NOx 감축 최대화해줘.',{},**opts)
    floor='2028년 12월까지 PM2.5 누적 최소 10kg도 목표에 추가해줘.'
    added=respond(first,floor,{},**opts)
    assert added['result']['document']['request']['goal']=='NOx'
    rows=calculation_source(added)['confirmed_inputs']
    assert [(row['label'],row['value']) for row in rows]==[('비교 기준','NOx 누적 직접 감축 최대화'),
        ('누적 PM2.5 최소 순감축 · 2027-01~2028-12 · kg',10.)]
    assert rows[0]['source_revision']==first['revision'] and applied_ai_inputs(added)==1
    repeated=respond(added,floor,{},**opts)
    assert applied_ai_inputs(repeated)==0 and len(calls)==2

    choice='예산 내 PM2.5 감축을 최대화하되'
    limit='첫해 NOx 최소 80kg을 추가해줘.'
    switched=respond(repeated,choice+' '+limit,{},**opts)
    assert [(row['quote'],row['value']) for row in calls[-1]]==[(choice,'PM2.5 누적 직접 감축 최대화'),(limit,80.)]
    plan=switched['result']['document']['request']
    assert plan['goal']=='PM2.5' and [row['minimum_kg'] for row in plan['targets']]==[10.,80.]
    answer=respond(switched,'기존 목표 달성에 드는 공공지원금을 최소화해줘.',{},**opts)
    assert [(row['label'],row['value']) for row in calls[-1]]==[('비교 기준','할인 공공지원금 최소화')]
    final=answer['result']['document']['request']
    assert final['mode']=='min_cost' and final['targets']==plan['targets'] and final['budget_krw']==plan['budget_krw']


def test_yearly_floor_cannot_be_met_with_previous_year_reductions():
    from pathway_support import policy
    from clicomap.planning.pathway_service import assess
    from clicomap.planning.policy_pathways_v2 import promote

    p=policy(24,capacity=[4]+[0]*23,orders=[4]+[0]*23,life_months=12)
    base=request(24,mode='evaluate',policies=[p],start='2027-04')
    edited,_=edit_request(base,'평가기간 전체 NOx 누적 200kg과 둘째 해 최소 120kg을 둘 다 달성해줘.')
    for record in (assess(edited),assess(promote(edited))):
        whole,second=record['targets']
        assert whole['status']=='pass' and whole['value_kg']==240.
        assert second['status']=='fail' and second['gap_kg']==120.
    for scenario in (base,promote(base)):
        feasible,_=edit_request(scenario,'평가 종료까지 NOx 누적 200kg을 명목 최소비용으로 달성해줘.')
        assert assess(feasible)['targets'][0]['status']=='pass'
        impossible,_=edit_request(scenario,'평가기간 전체 NOx 누적 200kg과 둘째 해 최소 120kg을 명목 최소비용으로 달성해줘.')
        assert assess(impossible)['status']=='diagnostic_no_feasible_plan'


def test_annual_minimum_keeps_each_effect_case_consistent_across_months():
    from pathway_support import policy
    from clicomap.planning.pathway_service import assess

    def facility(pid,duty,first,second):
        return policy(12,id=pid,pool=pid,orders=[1]+[0]*11,duty=duty,
                      effects_annual_kg={'a':{'NOx':first},'b':{'NOx':second}})

    early=facility('early',[1.]*6+[0.]*6,120.,60.)
    late=facility('late',[0.]*6+[1.]*6,60.,120.)
    base=request(12,mode='evaluate',policies=[early,late])
    changed,_=edit_request(base,'첫해 NOx를 최소 85kg 감축해줘.')
    doc=assess(changed)
    goal=doc['targets'][0]
    assert goal['value_kg']==90. and goal['status']=='pass'
    assert goal['scenario_totals_kg']=={'a':90.,'b':90.}
    assert goal['monthly_kg']==[10.]*6+[5.]*6
    assert sum(row['effects']['NOx']['known_low_kg'] for row in doc['monthly'])==60.


def test_current_record_compares_project_year_equation_with_analysis():
    from clicomap.assistant.conversation import new_state
    from streamlit.testing.v1 import AppTest

    changed,_=edit_request(request(start='2027-04'),'첫해 NOx 최소 80kg, 둘째 해 NOx 최소 120kg을 명목 최소비용으로 달성해줘.')
    state=calculate(new_state(),changed)
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                            'render(st.session_state["state"])', default_timeout=25)
    app.session_state['state']=state
    app.run()
    assert not app.exception and app.selectbox[0].value=='현재 계산 기록'
    summary=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(text in summary for text in ('2027-04~2028-03','2028-04~2029-03','12개월 합계','목표 80 kg 충족','목표 120 kg 충족'))
    for row in state['result']['tables']['사업연차별 감축 목표']:
        assert f"{row['최소감축_kg']:g} kg" in summary and row['상태']=='조건 충족'
