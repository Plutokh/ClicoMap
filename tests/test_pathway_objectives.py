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
