import pytest

from pathway_support import request
from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.pathway_edits import PUBLIC
from clicomap.planning import pathway_evidence
from clicomap.reporting.calculation_record import build


REGIONS={'regions':[dict(code='11680',name='서울특별시 강남구')]}
OPENING='서울 강남구에서 2027년 1월부터 2년간 보일러 지원을 검토해줘. 첫해 예산 1억원, 둘째 해 예산 1억원'


@pytest.fixture
def dialogue(monkeypatch):
    def public_plan(_resources,region,start,budgets,*,focus,goal):
        assert (region,focus)==('11680','boiler')
        return request(len(budgets)*12,start=start,goal=goal,cost_scope='public_support',
                       budget_krw=[value for budget in budgets for value in (budget,*([0]*11))])

    monkeypatch.setattr(pathway_evidence,'public_request',public_plan)
    monkeypatch.setattr(provider,'request_json',lambda _p,payload,_s,**_k:{'input_ids':[row['id'] for row in payload['source_inputs']]})

    def send(text,state=None,*,ai=True):
        return respond(state,text,REGIONS,use_llm=ai,config=object(),today='2026-12-03')
    return send


@pytest.mark.parametrize('separator',['. ', ', '])
def test_new_plan_with_goal_and_budgets_applies_the_same_objective_after_confirmation(dialogue,separator):
    goal='매년 NOx 최소 100kg을 명목 최소비용으로 달성해줘'
    pending=dialogue(OPENING+separator+goal+'.')
    assert pending['route']=='pathway' and not pending['result']
    assert '1년차 NOx 최소 100kg' in pending['clarification']['prompt']
    assert '명목 공공지원금 최소화' in pending['clarification']['prompt']
    final=dialogue(PUBLIC,pending)
    plan=final['result']['document']['request']
    assert (plan['mode'],plan['discount_rate'],plan['cost_scope'])==('min_cost',0.,'public_support')
    assert (plan['budget_krw'][0],plan['budget_krw'][12])==(100_000_000,100_000_000)
    assert [(row['month'],row['minimum_kg']) for row in plan['targets']]==[(11,100.),(23,100.)]
    source=calculation_source(final)['confirmed_inputs']
    assert len(source)==4 and all(row['quote']==goal for row in source)
    inputs,equations,outputs=build(final['result'])
    assert inputs[0].label==equations[0].label==outputs[0].label=='1년차 NOx'
    assert '명목 공공지원금 최소화' in inputs[0].expression and '12개월 합계' in equations[0].expression


def test_initial_goal_waits_for_a_short_basis_reply_and_preserves_the_written_value(dialogue):
    goal='2028년 12월까지 NOx 최소 100kg을 명목 최소비용으로 달성해줘'
    pending=dialogue(OPENING+'. '+goal+'.')
    assert pending['clarification']['choices']==['기한까지 누적 감축 목표','마감 월 한 달의 감축 목표']
    premature=dialogue(PUBLIC,pending)
    assert not premature['result'] and premature['clarification']['choices']==pending['clarification']['choices']
    final=dialogue('누적이야',premature)
    assert final['result']['document']['request']['targets']==[dict(kind='cumulative',month=23,species='NOx',minimum_kg=100.)]
    rows=calculation_source(final)['confirmed_inputs']
    assert all(row['quote']==goal and row['scope_quote']=='누적이야' for row in rows)
    inputs,equations,outputs=build(final['result'])
    assert inputs[0].label==equations[0].label==outputs[0].label=='2028-12 누적 NOx'
    assert 'max(0, 100 − 100) = 0 kg' in equations[0].expression and outputs[0].expression=='100 kg · 목표 100 kg 충족'


def test_missing_target_asks_only_for_target_and_public_cost_does_not_replace_total_project_cost(dialogue):
    pending=dialogue(OPENING+'. 명목 최소비용으로 계산해줘.',ai=False)
    assert '목표 물질과 감축량' in pending['clarification']['prompt']
    updated=dialogue('2028년 12월까지 NOx 누적 최소 100kg',pending,ai=False)
    assert updated['clarification']['choices']==[PUBLIC]
    finished=dialogue(PUBLIC,updated,ai=False)
    assert finished['result']['document']['request']['mode']=='min_cost'

    total=dialogue(OPENING+'. 매년 NOx 최소 100kg을 달성하는 총사업비 최소 계획을 계산해줘.')
    assert not total['result'] and '전체 사업비를 최소화하려면 설치비와 운영비' in total['clarification']['prompt']
    assert PUBLIC not in total['clarification']['choices']


def test_plan_objective_is_still_applied_when_region_is_supplied_later(dialogue):
    text=OPENING.replace('서울 강남구에서 ','')+'. 매년 NOx 최소 100kg을 달성해줘.'
    pending=dialogue(text)
    assert '대상 지역' in pending['clarification']['prompt']
    ready=dialogue('서울 강남구',pending)
    assert ready['clarification']['choices']==[PUBLIC]
    done=dialogue(PUBLIC,ready)
    assert [row['minimum_kg'] for row in done['result']['document']['request']['targets']]==[100.,100.]


def test_provider_failure_holds_the_objective_for_an_explicit_retry(dialogue,monkeypatch):
    from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION

    pending=dialogue(OPENING+'. 매년 NOx 최소 100kg을 명목 최소비용으로 달성해줘.')
    def timeout(*args,**kwargs):raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',timeout)
    failed=dialogue(PUBLIC,pending)
    assert not failed['result'] and failed['extraction']['failure_code']=='timeout'
    assert failed['fields']['pathway_draft']['objective_steps']==pending['fields']['pathway_draft']['objective_steps']
    monkeypatch.setattr(provider,'request_json',lambda _p,payload,_s,**_k:{'input_ids':[row['id'] for row in payload['source_inputs']]})
    done=dialogue(PROVIDER_RETRY_ACTION,failed)
    assert done['result']['document']['request']['mode']=='min_cost'
    assert len(calculation_source(done)['confirmed_inputs'])==4


def test_carbon_dioxide_target_remains_an_unresolved_input(dialogue):
    held=dialogue(OPENING+'. 매년 CO₂ 최소 100kg을 감축해줘.')
    assert not held['result'] and '별도 온실가스 배출계수' in held['clarification']['prompt']
    assert PUBLIC not in held['clarification']['choices']


def test_secondary_floor_does_not_replace_the_explicit_maximization_priority(dialogue):
    opening=OPENING+'. NOx 감축을 최대화하되 2028년 12월까지 PM2.5 누적 최소 10kg을 달성해줘.'
    pending=dialogue(opening)
    assert 'NOx 누적 직접 감축 최대화' in pending['clarification']['prompt']
    final=dialogue(PUBLIC,pending)
    plan=final['result']['document']['request']
    assert plan['goal']=='NOx' and plan['mode']=='max_reduction'
    assert plan['targets']==[dict(kind='cumulative',month=23,species='PM2.5',minimum_kg=10.)]
