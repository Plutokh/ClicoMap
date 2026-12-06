from copy import deepcopy

import pytest

from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_state import calculation_source
from clicomap.assistant.grounded_reply import PROVIDER_RETRY_ACTION, provider_retry
from clicomap.assistant.pathway_conversation import calculate
from clicomap.reporting.calculation_record import build
from pathway_support import policy, request


REGIONS=[
    {'code':'11680','name':'서울특별시 강남구'},
    {'code':'11710','name':'서울특별시 송파구'},
    {'code':'31140','name':'울산광역시 남구'},
]
RESOURCES={'regions':REGIONS}
HEALTH='산업 방지시설과 도로 청소차의 건강편익 기준으로 다시 비교해줘.'
EXPOSURE='같은 지역과 기간에서 주민이 실제로 마시는 초미세먼지 농도 기준으로 바꿔서 봐줘.'


def saved():
    policies=[policy(4,id='industry_filter',name='산업 방지시설',pool='factory',orders=[1,1,0,0]),
              policy(4,id='road_sweeper',name='도로 청소차',pool='roads',orders=[0,1,0,0])]
    plan=request(4,mode='evaluate',policies=policies,budget_krw=[50_000]*4)
    plan.update(region='11680',region_name='서울특별시 강남구')
    return calculate(new_state(),plan)


def ask(state,text,**options):
    return respond(state,text,RESOURCES,today='2026-12-03',**options)


def _accept(_,payload,__,**kwargs):
    return {'input_ids':[row['id'] for row in payload['source_inputs']]}


def test_plan_to_resident_exposure_preserves_the_scope_and_reads_the_real_spend(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    state=ask(original,EXPOSURE,use_llm=True,config=object())
    result=validate_result(state['result'])
    context=result['document']['context']
    assert context['mode']=='project' and context['outcome_focus']=='concentration'
    assert context['region']==['서울특별시 강남구']
    assert context['period']==['2027-01~2027-04 · 4개월']
    assert context['implementation']==['산업 방지시설','도로 청소차']
    assert not context.get('population') and result['metrics']==[]
    assert result['tables']['이어받은 배출·비용 계산'][0]['이전모형지출_원']==original['result']['document']['nominal_spend_krw']
    assert context['policy_handoff']['seal']==original['result']['seal']
    assert state['history'][-1]['result']==original['result']
    proof=calculation_source(state)['confirmed_inputs']
    assert {row['value'] for row in proof if row['key']=='assessment_handoff_outcome_focus'}=={'concentration'}
    actual,formulas,output=build(result)
    assert any('산업 방지시설' in cell.expression and '도로 청소차' in cell.expression for cell in actual)
    assert any('사업 지출 = ' in cell.expression for cell in formulas)
    assert any('인구' in cell.label for cell in formulas)
    assert any(cell.label=='이번 정책의 PM2.5 노출' and '자료 필요' in cell.expression for cell in output)


def test_plan_to_ozone_carries_costs_without_renaming_pm25_as_ozone(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    state=ask(original,'그 정책의 오존 농도는 어떻게 달라져요?',use_llm=True,config=object())
    result=validate_result(state['result'])
    context=result['document']['context']
    assert state['interpreter']=='compatible_llm' and context['outcome_focus']=='ozone'
    assert context['policy_handoff']['seal']==original['result']['seal']
    assert state['history'][-1]['result']==original['result']
    assert not result['metrics']
    actual,formulas,output=build(result)
    assert any(cell.label=='오존 농도 차이' for cell in formulas)
    assert any(cell.label=='이번 정책의 오존 농도' for cell in output)
    assert all('PM2.5 노출' not in cell.label for cell in actual+formulas+output)


def test_health_followup_asks_only_population_and_confirms_both_turns(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    pending=ask(original,HEALTH,use_llm=True,config=object())
    assert pending['interpreter']=='compatible_llm' and not pending['result']
    assert '대상은 누구' in pending['clarification']['prompt']
    state=ask(pending,'전체 주민',use_llm=True,config=object())
    assert state['result'] and not state['result']['metrics']
    assert state['result']['document']['context']['population']==['전체 주민']
    proof=calculation_source(state)['confirmed_inputs']
    assert {row['key']:row['value'] for row in proof}=={
        'assessment_handoff_outcome_focus':'health','assessment_handoff_population':'전체 주민',
        'assessment_handoff_implementation':'산업 방지시설 / 도로 청소차'}
    assert 'assessment' not in state['result']['document']
    reopened=ask(state,'기간별 실행계획 열기')
    assert reopened['route']=='pathway' and reopened['result']==original['result']


def test_explicit_region_period_and_budget_never_relabel_the_original_numbers(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    state=ask(saved(),'송파구에서 2년간 예산 3억원으로 같은 정책의 건강편익을 전체 주민 기준으로 비교해줘.',
              use_llm=True,config=object())
    doc=state['result']['document']
    context=doc['context']
    assert doc['context']['region']==['서울특별시 송파구'] and context['period']==['2년간']
    assert context['policy_handoff']['region']=='11680' and context['handoff_target']['region']=='11710'
    assert all(row['적용범위']=='이전 조건의 배출·비용 참고' for row in state['result']['tables']['이어받은 배출·비용 계산'])
    assert any(row['label']=='이번에 제시한 예산' and row['value']=='300,000,000원' for row in state['result']['inputs'])
    assert state['result']['metrics']==[]


def test_changed_policy_subset_is_kept_separate_from_joint_totals():
    state=ask(saved(),'산업 방지시설만 주민 노출 농도로 비교해줘.')
    assert state['result'],state['clarification']
    context=state['result']['document']['context']
    assert context['implementation']==['산업 방지시설'] and context['handoff_target']['policies']==['industry_filter']
    assert all(row['정책']=='산업 방지시설, 도로 청소차' and row['적용범위']=='이전 조건의 배출·비용 참고'
               for row in state['result']['tables']['이어받은 배출·비용 계산'])


def test_public_case_can_be_opened_separately_and_return_to_the_project_scope():
    original=saved()
    project=ask(original,EXPOSURE)
    public=ask(project,'수도권 공개 연간 사례를 보여줘.')
    assert public['result']['document']['assessment']
    assert '이어받은 배출·비용 계산' not in public['result']['tables']
    returned=ask(public,'원래 사업의 주민 노출 농도로 다시 볼게.')
    assert returned['result'] and not returned['result']['metrics']
    assert returned['result']['document']['context']['region']==['서울특별시 강남구']
    assert returned['result']['document']['context']['policy_handoff']['seal']==original['result']['seal']


def test_region_ambiguity_retains_other_input_and_blocks_using_the_preceding_district():
    held=ask(saved(),'광주시에서 전체 주민 건강편익 기준으로 비교해줘.')
    assert not held['result'] and '광주시' in held['clarification']['prompt']
    assert held['fields']['iam_request']['population']==['전체 주민']
    wait=ask(held,'같은 기간으로 봐줘.')
    assert not wait['result'] and '광주시' in wait['clarification']['prompt']
    corrected=ask(wait,'울산 남구')
    assert corrected['result'],corrected['clarification']
    assert corrected['result']['document']['context']['region']==['울산광역시 남구']
    assert corrected['result']['document']['context']['population']==['전체 주민']


def test_provider_retry_reuses_the_original_plan_snapshot(monkeypatch):
    original=saved()
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kwargs: {'input_ids':[]})
    held=ask(original,EXPOSURE,use_llm=True,config=object())
    assert held['result']==original['result'] and provider_retry(held)
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    state=ask(held,PROVIDER_RETRY_ACTION,use_llm=True,config=object())
    assert state['result']['document']['context']['policy_handoff']['seal']==original['result']['seal']
    assert state['result']['metrics']==[] and calculation_source(state)['confirmed_inputs']


def test_unsealed_plan_is_not_used_as_an_authoritative_source():
    original=deepcopy(saved())
    original['result']['document']['request']['region_name']='변경한 지역'
    state=ask(original,EXPOSURE)
    assert 'policy_handoff' not in state.get('fields',{}).get('iam_request',{})


def test_short_restriction_context_keeps_the_evaluation_window_and_discontinuous_active_days():
    import pandas as pd
    from clicomap.assistant.traffic_intake import CONFIRM

    resources={**RESOURCES,'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',nox_tpy=365.)])}
    first=respond(None,'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',resources,today='2026-12-03')
    previous=respond(first,CONFIRM,resources,today='2026-12-03')
    assert previous['result']['kind']=='comparison',previous['clarification']
    state=respond(previous,EXPOSURE,resources,today='2026-12-03')
    context=state['result']['document']['context']
    assert context['period']==['2026-11-09~2026-11-15 · 7일']
    assert context['policy_handoff']['kind']=='comparison'
    active_dates=state['result']['tables']['이전 분석의 지정 시행일'][0]
    assert active_dates['시행일수']==5 and '2026-11-14' not in active_dates['시행일']
    assert set(context['implementation'])=={'차량 운행제한'} and not state['result']['metrics']


def test_portfolio_handoff_preserves_the_support_budget_boundary():
    from clicomap.assistant.portfolio import _portfolio_v1
    from portfolio_support import resources

    material=resources()
    fields=dict(region='11680',years=3,budget_million=100,portfolio_goal='NOx',portfolio_basis='references_confirmed',
                bus_capacity=3,boiler_capacity=60)
    opening='서울 강남구에서 3년간 경유버스와 보일러 지원금 1억원으로 비교해줘.'
    frozen=_portfolio_v1(fields,material,opening,'2026-12-03')
    previous={**new_state(), 'route':'portfolio','result':frozen,'fields':fields,'revision':1,'question':opening}
    state=respond(previous,EXPOSURE,material,today='2026-12-03')
    context=state['result']['document']['context']
    assert context['policy_handoff']['kind']=='portfolio' and context['policy_handoff']['budget_krw']==100_000_000
    assert context['period']==['2026-12-03~2029-12-02 · 3년']
    assert all(row['비용구분']=='공공지원 예약액' for row in state['result']['tables']['이어받은 배출·비용 계산'])
    assert state['result']['metrics']==[]


def test_result_page_shows_the_inherited_scope_without_opening_details():
    from streamlit.testing.v1 import AppTest

    state=ask(saved(),EXPOSURE)
    app=AppTest.from_string('import streamlit as st\n'
                            'from clicomap.dashboard.compact_regional_iam import render_result\n'
                            'render_result(st.session_state.result)',default_timeout=35)
    app.session_state['result']=state['result']
    app.run()
    assert not app.exception and not app.metric
    assert any('서울특별시 강남구' in caption.value and '산업 방지시설' in caption.value
               and '2027-01~2027-04' in caption.value for caption in app.caption)


def test_keep_uses_the_latest_scope_and_restore_only_touches_named_fields(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()

    def step(state,text):
        answer=ask(state,text,use_llm=True,config=object())
        assert answer['result'] and answer['interpreter']=='compatible_llm',answer['clarification']
        assert not answer['result']['metrics']
        return answer

    changed=step(original,'송파구에서 2년간 전체 주민 건강편익을 검토해줘.')
    held=step(changed,'같은 기간, 같은 지역에서 주민 노출 농도를 먼저 봐줘.')
    assert held['result']['document']['context']['period']==['2년간']
    assert held['result']['document']['context']['region']==['서울특별시 송파구']
    restored=step(held,'지역은 원래대로, 기간은 그대로 봐줘.')
    proof={row['key']:row['value'] for row in calculation_source(restored)['confirmed_inputs']}
    assert proof['assessment_handoff_region']=='서울특별시 강남구'
    ctx=restored['result']['document']['context']
    assert ctx['period']==['2년간'] and ctx['population']==['전체 주민'] and ctx['outcome_focus']=='concentration'
    assert all(row['적용범위']=='이전 조건의 배출·비용 참고' for row in restored['result']['tables']['이어받은 배출·비용 계산'])
    restored=step(restored,'최초 평가 기간으로 돌아가서 봐줘.')
    ctx=restored['result']['document']['context']
    assert ctx['period']==['2027-01~2027-04 · 4개월'] and ctx['policy_handoff']['seal']==original['result']['seal']
    assert all(row['적용범위'].startswith('선택한 지역') for row in restored['result']['tables']['이어받은 배출·비용 계산'])


@pytest.mark.parametrize('turn',['산업 방지시설만 봐줘.','도로 청소차를 빼줘.','도로 청소차 대신 산업 방지시설을 봐줘.'])
def test_candidate_edits_are_set_operations_and_can_be_reversed(turn):
    source=ask(saved(),EXPOSURE)
    one=ask(source,turn)
    assert one['result']['document']['context']['implementation']==['산업 방지시설']
    invalid=ask(one,'산업 방지시설도 빼줘.')
    assert not invalid['result'] and '남는 정책 후보' in invalid['clarification']['prompt']
    chosen=ask(invalid,'산업 방지시설')
    assert chosen['result']['document']['context']['implementation']==['산업 방지시설']
    again=ask(chosen,'도로 청소차도 다시 포함해줘.')
    assert again['result']['document']['context']['implementation']==['산업 방지시설','도로 청소차']


def test_budget_and_operating_days_keep_the_assessment_and_are_separately_restored():
    source=ask(saved(),EXPOSURE)
    changed=ask(source,'예산 3억원 말고 2억원으로 바꾸고 가동 일수는 8일로 잡아줘.')
    assert changed['result'],changed['clarification']
    ctx=changed['result']['document']['context']
    assert ctx['period']==source['result']['document']['context']['period']
    assert ctx['handoff_target']['execution_changed'] and ctx['handoff_target']['budget_changed']
    inputs,_,_=build(changed['result'])
    assert any(row.label=='이번에 제시한 예산' and '200,000,000원' in row.expression for row in inputs)
    assert any(row.label=='이번에 제시한 실행 조건' and '8일' in row.expression for row in inputs)
    pending=ask(changed,'예산 3억원 또는 4억원으로 검토해줘.')
    assert not pending['result'] and '예산 한도' in pending['clarification']['prompt']
    answer=ask(pending,'4억원으로')
    assert answer['result']['document']['context']['handoff_literals']['budget']['value']=='400,000,000원'
    restored=ask(answer,'원래 예산으로 돌려줘.')
    assert not restored['result']['document']['context']['handoff_target'].get('budget_changed')
    assert restored['result']['document']['context']['handoff_target']['execution_changed']
    restored=ask(restored,'처음 조건 전체로 돌아가줘.')
    assert restored['result']['document']['context']['handoff_target']==source['result']['document']['context']['handoff_target']


def test_daily_assessment_checks_the_exact_start_even_when_duration_is_the_same():
    import pandas as pd
    from clicomap.assistant.traffic_intake import CONFIRM

    resources={**RESOURCES,'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',nox_tpy=365.)])}
    first=respond(None,'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',resources,today='2026-12-03')
    previous=respond(first,CONFIRM,resources,today='2026-12-03')
    assessment=respond(previous,EXPOSURE,resources,today='2026-12-03')
    modified=respond(assessment,'2026-11-16부터 7일간으로 평가 기간을 바꿔줘.',resources,today='2026-12-03')
    assert modified['result']['document']['context']['period']==['2026-11-16~2026-11-22 · 7일']
    assert all(row['적용범위']=='이전 조건의 배출·비용 참고' for row in modified['result']['tables']['이어받은 배출·비용 계산'])
    exact=respond(modified,'평가 기간은 2026년 11월 9일부터 2026년 11월 15일까지로요.',resources,today='2026-12-03')
    assert exact['result']['document']['context']['handoff_target']['period']=='saved'


def test_return_recalculates_the_same_native_pathway_with_direct_emissions_and_cost(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    exposure=ask(original,EXPOSURE,use_llm=True,config=object())
    opened=ask(exposure,'앞선 비용·배출 비교 열기')
    assert opened['result']==original['result']
    recalculated=ask(exposure,'농도는 됐고 같은 조건에서 직접 PM10과 총비용만 다시 계산해줘.',use_llm=True,config=object())
    result=validate_result(recalculated['result'])
    assert result['kind']=='pathway'
    assert result['document']['totals']==original['result']['document']['totals']
    assert result['document']['nominal_spend_krw']==original['result']['document']['nominal_spend_krw']
    proof=calculation_source(recalculated)['confirmed_inputs']
    assert {row['key']:row['value'] for row in proof}=={'assessment_return_outcome':'배출·비용'}
    actual,steps,outputs=build(result)
    assert actual[0].label=='이어받아 다시 계산한 조건'
    assert any('설치' in row.expression and '운영' in row.expression for row in steps)
    assert any('PM10' in row.label for row in outputs)


def test_return_applies_the_corrected_total_at_the_confirmed_fiscal_month(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    changed=ask(ask(original,EXPOSURE),'예산 2억원으로 바꿔줘.')
    held=ask(changed,'건강편익 말고 이전 NOx·비용 계산으로 돌아가고, 이번에는 4억원으로 계산해줘.',use_llm=True,config=object())
    assert held['result']==changed['result'] and '400,000,000원' in held['clarification']['prompt']
    done=ask(held,'2027년 2월',use_llm=True,config=object())
    result=validate_result(done['result'])
    request=result['document']['request']
    assert request['budget_krw']==[50_000,399_850_000,50_000,50_000]
    assert request['policies']==original['result']['document']['request']['policies']
    assert result['document']['nominal_spend_krw']==original['result']['document']['nominal_spend_krw']
    proof={row['key']: row for row in calculation_source(done)['confirmed_inputs']}
    assert proof['assessment_return_budget']['value']==400_000_000
    assert proof['assessment_return_month']['quote']=='2027년 2월'
    assert any('399,850,000 + 다른 달 교부 150,000 = 400,000,000원' in row.expression for row in build(result)[1])
    after=ask(done,'2027년 2월 예산은 350,000,000원으로 수정해줘.')
    assert after['result']['document']['request']['budget_krw'][1]==350_000_000
    assert not any(row.label=='예산 대입' for row in build(after['result'])[1])


def test_return_blocks_unverified_region_and_can_resume_after_one_correction(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    exposure=ask(original,EXPOSURE)
    changed=ask(exposure,'송파구에서 산업 방지시설만 봐줘.')
    held=ask(changed,'같은 조건에서 비용과 감축량을 다시 계산해줘.')
    assert held['result']==changed['result'] and '바꾼 지역' in held['clarification']['prompt']
    done=ask(held,'지역은 원래대로',use_llm=True,config=object())
    result=validate_result(done['result'])
    assert [p['id'] for p in result['document']['request']['policies']]==['industry_filter']
    assert result['document']['request']['region']=='11680'
    assert result['document']['nominal_spend_krw']<original['result']['document']['nominal_spend_krw']


def test_return_to_a_longer_plan_requires_the_extra_period_basis(monkeypatch):
    from clicomap.assistant.pathway_horizon import REPEAT_MONTHS

    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    exposure=ask(saved(),EXPOSURE)
    changed=ask(exposure,'평가 기간은 8개월로 바꿔줘.')
    pending=ask(changed,'지금 조건으로 배출량과 사업비를 다시 계산해줘.')
    assert REPEAT_MONTHS in pending['clarification']['choices']
    result=ask(pending,REPEAT_MONTHS,use_llm=True,config=object())
    doc=validate_result(result['result'])['document']
    assert len(doc['monthly'])==8 and sum(doc['request']['budget_krw'])==400_000
    proof=calculation_source(result)['confirmed_inputs']
    assert any(row['key']=='assessment_return_period' and row['context_quotes']==[REPEAT_MONTHS] for row in proof)


def test_return_replays_a_native_comparison_with_its_saved_discontinuous_days():
    import pandas as pd
    from clicomap.assistant.traffic_intake import CONFIRM

    resources={**RESOURCES,'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',nox_tpy=365.)])}
    first=respond(None,'서울 강남구 2026-11-09부터 일주일 동안 평일에만 차량2부제',resources,today='2026-12-03')
    original=respond(first,CONFIRM,resources,today='2026-12-03')
    exposure=ask(original,EXPOSURE)
    done=ask(exposure,'기존 배출량과 비용을 예산 5천만원으로 다시 계산해줘.')
    result=validate_result(done['result'])
    assert result['kind']=='comparison'
    assert result['document']['request']['budget_million']==50
    prior=original['result']['document']['request']['candidates']
    assert result['document']['request']['candidates']==prior


def test_return_to_a_portfolio_keeps_the_public_support_boundary_and_source_snapshot():
    from clicomap.assistant.portfolio import _portfolio_v1
    from portfolio_support import resources

    material=resources()
    fields=dict(region='11680',years=3,budget_million=100,portfolio_goal='NOx',portfolio_basis='references_confirmed',
                bus_capacity=3,boiler_capacity=60)
    opening='서울 강남구에서 3년간 경유버스와 보일러 지원금 1억원으로 비교해줘.'
    frozen=_portfolio_v1(fields,material,opening,'2026-12-03')
    previous={**new_state(),'route':'portfolio','result':frozen,'fields':fields,'revision':1,'question':opening}
    exposure=ask(previous,EXPOSURE)
    held=ask(exposure,'같은 조건에서 총비용을 다시 계산해줘.')
    assert '공공지원 예약액' in held['clarification']['prompt']
    done=ask(held,'공공지원금 기준으로 계산')
    result=validate_result(done['result'])
    assert result['kind']=='portfolio' and result['document']['request']['budget_scope']=='public_support_reserve'
    assert result['document']['request']['budget_krw']==100_000_000
    assert result['document']['source_snapshot']==frozen['document']['source_snapshot']


def test_original_calculation_stays_available_after_the_review_history_rolls():
    original=saved()
    state=ask(original,EXPOSURE)
    for count in range(11,23):
        state=ask(state,f'평가 기간은 {count}개월로 바꿔줘.')
    assert len(state['history'])==10 and any(row['result']['seal']==original['result']['seal'] for row in state['history'])
    assert ask(state,'앞선 비용·배출 비교 열기')['result']==original['result']


def test_return_provider_rejection_stops_before_solver_and_can_retry(monkeypatch):
    original=ask(saved(),EXPOSURE)
    from clicomap.assistant import pathway_conversation

    trace=[]
    calculate_again=pathway_conversation.calculate

    def called(*args,**kwargs):
        trace.append(1)
        return calculate_again(*args,**kwargs)

    monkeypatch.setattr(pathway_conversation,'calculate',called)
    monkeypatch.setattr('clicomap.assistant.provider.request_json',lambda *_args,**_kwargs: {'input_ids':[]})
    held=ask(original,'같은 조건에서 NOx와 사업비를 다시 계산해줘.',use_llm=True,config=object())
    assert held['result']==original['result'] and provider_retry(held) and not trace
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    done=ask(held,PROVIDER_RETRY_ACTION,use_llm=True,config=object())
    assert len(trace)==1 and done['result']['kind']=='pathway' and calculation_source(done)['confirmed_inputs']


RECALCULATE='그 조건을 기존 실행계획에 반영해서 배출량과 사업비를 다시 계산해줘.'


def test_scoped_duty_does_not_change_assessment_window_or_comparison_candidates(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original=saved()
    exposure=ask(original,EXPOSURE)
    adjusted=ask(exposure,'2027년 2월 산업 방지시설 가동률은 60%로 바꿔줘.')
    ctx=adjusted['result']['document']['context']
    assert ctx['period']==['2027-01~2027-04 · 4개월']
    assert ctx['implementation']==['산업 방지시설','도로 청소차']
    assert ctx['handoff_target']['execution_changed']
    done=ask(adjusted,RECALCULATE,use_llm=True,config=object())
    result=validate_result(done['result'])
    doc=result['document']
    expected=deepcopy(original['result']['document']['request'])
    expected['policies'][0]['duty'][1]=.6
    assert {k:v for k,v in doc['request'].items() if k!='provenance'}=={k:v for k,v in expected.items() if k!='provenance'}
    assert doc['monthly'][1]['operation_krw']==220. and doc['monthly'][1]['effects']['NOx']['known_low_kg']==11.
    proof={row['key'].split(':')[-1]:row['value'] for row in calculation_source(done)['confirmed_inputs'] if ':duty:' in row['key']}
    assert proof=={'2027-02':'2027-02','2027-02_value':60.}
    table=result['tables']['대기 검토에서 반영한 가동·참여 조건'][0]
    assert table['적용입력']==60. and table['단위']=='%' and table['전체정책운영비_원']==220.
    inputs,formulas,output=build(result)
    assert inputs[0].label=='산업 방지시설 가동률 · 2027-02'
    assert '60% ÷ 100 = 0.6' in formulas[0].expression and '220원' in output[0].expression


def test_missing_operating_scope_asks_for_month_and_policy_without_reasking_the_rate(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    review=ask(ask(saved(),EXPOSURE),'가동률을 55%로 바꿔줘.')
    pending=ask(review,RECALCULATE)
    assert '연도와 월' in pending['clarification']['prompt']
    month=ask(pending,'2월')
    assert '어느 정책' in month['clarification']['prompt'] and month['result']==review['result']
    answer=ask(month,'산업 방지시설',use_llm=True,config=object())
    assert answer['result']['document']['request']['policies'][0]['duty'][1]==.55
    rows=[row for row in calculation_source(answer)['confirmed_inputs'] if ':duty:' in row['key']]
    assert len(rows)==2 and all(row['scope_quote']=='산업 방지시설' and '2월' in row['context_quotes'] for row in rows)


@pytest.mark.parametrize(('reply','denominator'),[('전체 달력일 기준',28),('25일',25)])
def test_operating_days_are_normalized_only_after_a_confirmed_denominator(monkeypatch,reply,denominator):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    review=ask(ask(saved(),EXPOSURE),'2월 산업 방지시설 가동 일수는 20일로 바꿔줘.')
    pending=ask(review,RECALCULATE)
    assert '100% 가동' in pending['clarification']['prompt']
    answer=ask(pending,reply,use_llm=True,config=object())
    result=validate_result(answer['result'])
    assert result['document']['request']['policies'][0]['duty'][1]==20/denominator
    proof=next(row for row in calculation_source(answer)['confirmed_inputs'] if row['key'].endswith('_days'))
    assert proof['value']==20 and reply in proof['context_quotes']
    assert f'20일 ÷ 기준 {denominator}일' in build(result)[1][0].expression


def test_separate_rates_use_their_original_calendar_and_do_not_overwrite_each_other(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    review=ask(saved(),EXPOSURE)
    text='다음 달 산업 방지시설 가동률을 10%p 내려줘. 그리고 2027년 3월 도로 청소차 참여율을 80%로 바꿔줘.'
    review=respond(review,text,RESOURCES,today='2026-12-27')
    result=respond(review,RECALCULATE,RESOURCES,today='2027-01-05',use_llm=True,config=object())
    doc=validate_result(result['result'])['document']
    factory,road=doc['request']['policies']
    assert factory['duty']==[.9,1.,1.,1.] and road['participation']==[1.,1.,.8,1.]
    equations='\n'.join(row.expression for row in build(result['result'])[1])
    assert '2026-12 + 1개월 = 2027-01' in equations and '100% − 10%p = 90%' in equations and '⌊5 × 0.8⌋ = 4' in equations


def test_conflicting_same_month_rates_wait_for_the_final_value(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    review=ask(ask(saved(),EXPOSURE),'2월 산업 방지시설 가동률 60%. 그리고 2월 산업 방지시설 가동률 70%.')
    pending=ask(review,RECALCULATE)
    assert '최종 비율' in pending['clarification']['prompt'] and pending['result']==review['result']
    done=ask(pending,'65%로',use_llm=True,config=object())
    assert done['result']['document']['request']['policies'][0]['duty'][1]==.65


def test_partial_month_and_frozen_actuals_need_scope_confirmation_without_changing_the_rate():
    plan=deepcopy(saved()['result']['document']['request'])
    plan['frozen_months']=1
    source=calculate(new_state(),plan)
    review=ask(ask(source,EXPOSURE),'2027-02-15부터 산업 방지시설 가동률 60%로 바꿔줘.')
    partial=ask(review,RECALCULATE)
    assert '일자가 포함' in partial['clarification']['prompt'] and partial['result']==review['result']
    frozen=ask(partial,'2027년 1월')
    assert '확정된 과거' in frozen['clarification']['prompt'] and frozen['result']==review['result']
    ready=ask(frozen,'2027년 2월')
    assert ready['result']['document']['request']['policies'][0]['duty']==[1.,.6,1.,1.]


def test_road_cleaning_workdays_are_native_order_units(monkeypatch):
    from clicomap.assistant.sector_portfolio_question import _request
    from clicomap.planning.policy_pathways_v3 import promote
    from portfolio_support import resources

    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    material=resources()
    plan=promote(_request(dict(region='11680',start='2027-01',years=1,budget=400_000_000.,
                               goal='PM10',public_reference=True,policies={}),material['regions']))
    plan['mode']='evaluate'
    for item in plan['policies']:
        item['orders']=[0]*plan['months']
    rental=next(p for p in plan['policies'] if p['id']=='road_rental')
    review=ask(calculate(new_state(),plan),EXPOSURE)
    change=ask(review,'2월 도로 분진흡입차 임차 작업일수는 4일로 바꿔줘.')
    done=ask(change,RECALCULATE,use_llm=True,config=object())
    result=validate_result(done['result'])
    doc=result['document']
    assert doc['monthly'][1]['new_units']['road_rental']==4 and doc['monthly'][1]['new_units']['road_extra']==0
    assert doc['monthly'][1]['operation_krw']==rental['opex_krw'][1]*4
    assert next(p for p in doc['request']['policies'] if p['id']=='road_rental')['duty']==rental['duty']
    rows=result['tables']['대기 검토에서 반영한 가동·참여 조건']
    assert rows[0]['단위']=='일' and rows[0]['적용입력']==4
    assert '4일 ×' in build(result)[1][0].expression and '작업 4일' in build(result)[2][0].expression
    assert any(':road_rental:orders:' in row['key'] and row['value']==4 for row in calculation_source(done)['confirmed_inputs'])


def _dated_comparison(*,start='2026-11-09',days=7,excluded=(),weekday=tuple(range(5))):
    import pandas as pd
    from clicomap.assistant.conversation_models import comparison

    resources={**RESOURCES,'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',nox_tpy=365.)])}
    fields=dict(region='11680',group='short',policy='vehicle_restriction',traffic_scheme='alternating_plates_v1',
                traffic_basis='screening_v1',start=start,days=days,traffic_calendar=dict(weekdays=list(weekday),excluded=list(excluded)),
                investment=5.,operating=.2,savings=.05,budget_million=20.)
    prompt='서울 강남구에서 차량 2부제 시행 시의 비용과 NOx 배출을 계산해줘.'
    original=comparison(fields,resources,prompt,'2026-12-03')
    return {**new_state(),'route':'comparison','revision':1,'result':original,'fields':fields,'question':prompt},resources


def test_return_uses_new_calendar_days_and_the_same_declared_cost_basis(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original,resources=_dated_comparison()
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    review=ask(review,'평가 기간은 2026-11-16부터 2026-11-22까지로 바꿔줘.')
    review=ask(review,'월·수·금요일만 시행하고, 2026-11-18일은 빼줘.')
    result=ask(review,RECALCULATE,use_llm=True,config=object())
    validated=validate_result(result['result'])
    doc=validated['document']
    assert doc['request']['candidates'][1]['active_dates']==['2026-11-16','2026-11-20']
    assert doc['candidates'][1]['reductions']['NOx']==1.
    assert doc['candidates'][1]['net_present_cost_million']==5.3
    assert doc['candidates'][1]['gross_cost_million']==5.4
    assert doc['baseline']==original['result']['document']['baseline']
    rows=validated['tables']['차량 규제 일자별 시행 판단']
    assert rows[0]['상태']=='시행' and rows[2]['상태']=='지정 제외' and rows[6]['상태']=='요일 제외'
    proof={row['key'].removeprefix('assessment_return_calendar_'):row['value'] for row in calculation_source(result)['confirmed_inputs']}
    assert dict(start='2026-11-16',end='2026-11-22',weekdays=[0,2,4],excluded=['2026-11-18']).items()<=proof.items()
    inputs,formulas,outputs=build(validated)
    assert '이전 2026-11-09~2026-11-15' in inputs[0].expression
    assert '7 − 요일 제외 4 − 지정 제외 1' in formulas[0].expression
    assert outputs[0].expression=='2 일'
    assert any('530 만원' in row.expression for row in outputs)


def test_only_the_out_of_window_exception_needs_confirmation_and_its_removal_keeps_new_dates():
    original,resources=_dated_comparison(excluded=['2026-11-11'])
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    pending=ask(review,'2026-11-16부터 2026-11-22까지로 바꿔줘.')
    assert not pending['result'] and '제외일' in pending['clarification']['prompt']
    fixed=ask(pending,'제외일 해제')
    assert fixed['result']['document']['context']['period']==['2026-11-16~2026-11-22 · 7일']
    result=ask(fixed,RECALCULATE)['result']
    assert result['document']['request']['candidates'][1]['active_dates']==[f'2026-11-{day}' for day in range(16,21)]


def test_return_keeps_relative_year_boundary_and_uses_leap_denominators(monkeypatch):
    from math import isclose

    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original,resources=_dated_comparison(start='2027-12-20')
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    review=ask(review,'시작은 2027년 12월 29일, 끝은 다음 해 1월 3일로 바꿔줘. 매일 시행해줘.')
    done=ask(review,RECALCULATE,use_llm=True,config=object())
    result=validate_result(done['result'])
    expected=365.*(3/365+3/366)*.5
    assert isclose(result['document']['candidates'][1]['reductions']['NOx'],expected)
    assert any('3/365 + 3/366' in row.expression for row in build(result)[1])
    proof={row['key']:row for row in calculation_source(done)['confirmed_inputs']}
    assert proof['assessment_return_calendar_end']['value']=='2028-01-03'
    assert '다음 해' in proof['assessment_return_calendar_end']['quote']


def test_bare_date_reasks_only_its_role_and_charters_a_no_day_window_as_pending():
    original,resources=_dated_comparison(weekday=(5,6))
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    waiting=ask(review,'2026-11-13')
    assert '시작일로 쓸까요' in waiting['clarification']['prompt']
    empty=ask(waiting,'종료일이요')
    assert '시행일이 없습니다' in empty['clarification']['prompt']
    review=ask(empty,'평일만 시행')
    result=ask(review,RECALCULATE)['result']
    assert result['document']['request']['candidates'][1]['active_dates']==[f'2026-11-{day:02d}' for day in range(9,14)]


def test_calendar_change_respects_new_explicit_daily_cost_and_compliance(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original,resources=_dated_comparison()
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    changed=ask(review,'2026-11-16부터 2026-11-22까지, 일 운영비 40만원, 준수율은 60%로 바꿔줘.')
    assert changed['result'],changed['clarification']
    final=ask(changed,RECALCULATE,use_llm=True,config=object())
    result=validate_result(final['result'])
    assert result['document']['candidates'][1]['reductions']['NOx']==1.5
    assert result['document']['candidates'][1]['gross_cost_million']==7.
    assert result['document']['candidates'][1]['net_present_cost_million']==6.75
    proof={row['key']:row['value'] for row in calculation_source(final)['confirmed_inputs']}
    assert proof['assessment_return_calendar_operating']==.4
    assert proof['assessment_return_calendar_traffic_compliance_pct']==60.


def test_ambiguous_cost_stays_pending_across_a_valid_weekday_edit(monkeypatch):
    monkeypatch.setattr('clicomap.assistant.provider.request_json',_accept)
    original,resources=_dated_comparison()
    review=respond(original,EXPOSURE,resources,today='2026-12-03')
    held=ask(review,'운영비 40만원으로 바꿔줘.')
    assert '하루 단위' in held['clarification']['prompt']
    held=ask(held,'월·수·금요일만 시행해줘.')
    assert '하루 단위' in held['clarification']['prompt']
    resolved=ask(held,'하루 기준이에요.')
    assert resolved['result'] and not resolved['clarification']
    final=ask(resolved,RECALCULATE,use_llm=True,config=object())
    result=validate_result(final['result'])
    assert result['document']['request']['candidates'][1]['operating']==.4
    assert result['document']['request']['candidates'][1]['active_dates']==['2026-11-09','2026-11-11','2026-11-13']
    proof=next(row for row in calculation_source(final)['confirmed_inputs'] if row['key']=='assessment_return_calendar_operating')
    assert proof['quote']=='하루 기준이에요.' and proof['context_quotes']==['운영비 40만원']
