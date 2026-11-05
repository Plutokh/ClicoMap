"""The evaluator may add missing context, never overwrite an explicit horizon."""
import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('novice_audit',Path(__file__).resolve().parents[1]/'scripts/evaluate_novice_policy_questions.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


def state(fields,prompt):return dict(route='portfolio',fields=fields,clarification=dict(prompt=prompt,choices=[]))


def test_support_count_design_confirmation_adds_no_arbitrary_period_or_emission_goal():
    from clicomap.assistant.capacity_intake import REFERENCE
    s=state(dict(quantity_mode='support_count_v1',region='11680',budget_million=50),'과거 단가를 신규 설계에 참고할까요?')
    s['clarification']['choices']=[REFERENCE]
    action,reason=audit.continuation(s,'강남구 보일러5천만원으로 몇 가구 지원하나요?',[])
    assert action==REFERENCE and '가상 조건' in reason
    assert audit.continuation(s,'같은 질문',[REFERENCE])[0] is None


@pytest.mark.parametrize('question',['지금 신청 가능한 사업으로 몇 가구 지원하나요?','현재 공고의 잔여 물량이 몇 가구인가요?','지난해 실제로 몇 가구 지원했나요?'])
def test_evaluator_does_not_change_actual_program_query_to_a_new_design(question):
    from clicomap.assistant.capacity_intake import REFERENCE
    s=state(dict(quantity_mode='support_count_v1'),'신규 설계에 참고할까요?');s['clarification']['choices']=[REFERENCE]
    assert audit.continuation(s,question,[])[0] is None


def test_financial_only_scope_is_a_user_decision_not_an_evaluator_default():
    from clicomap.assistant.capacity_intake import FINANCIAL_ONLY
    s=state(dict(quantity_mode='support_count_v1',decision_context='health'),'건강 기준과 별도로 물량만 볼까요?')
    s['clarification']['choices']=[FINANCIAL_ONLY]
    assert audit.continuation(s,'건강편익을 우선한 정책의 지원 가구 수',[])[0] is None


def test_inventory_proxy_is_an_explicit_added_scenario_and_never_overrides_observed_only():
    from clicomap.assistant.inventory_proxy_intake import CONFIRM
    s=state(dict(region='11680',years=3),'공통 계수·부피 기준과 방지처리0의 별도 시나리오를 선택할까요?')
    s['clarification']['choices']=[CONFIRM]
    action,reason=audit.continuation(s,'NOx와 SOx를 함께 평가해주세요.',[])
    assert action==CONFIRM and '가상 조건' in reason
    assert audit.continuation(s,'NOx와 SOx를 함께 평가해주세요.',[CONFIRM])[0] is None
    s['fields']['evidence_preference']='observed_only'
    assert audit.continuation(s,'실측 자료만 사용해주세요.',[])[0] is None


def test_joint_feasibility_question_does_not_invent_a_primary_pollutant():
    s=state(dict(nox_minimum_tonnes=.2,sox_minimum_tonnes=0,region='11680',years=1),
        '무엇을 우선해서 줄일까요? 서로 다른 물질의 톤수를 더하지 않습니다.')
    s['clarification']['choices']=['NOx 우선','직접 PM2.5 우선']
    action,reason=audit.continuation(s,'NOx를200kg 줄이면서 SOx가 늘지 않는 조합이 가능한가요?',[])
    assert action is None and '우선순위' in reason


def test_supported_month_range_in_a_missing_period_prompt_is_not_a_rejected_six_month_request():
    q='평가할 연수(1~3년),1~36개월 또는 실제 시작·종료일을 알려주세요.'
    s=state(dict(calendar_mode='execution_v1'),q)
    answer,reason=audit.continuation(s,'기간이 없는 질문',[])
    assert answer=='1년 동안 검토합니다.' and '가상 조건' in reason
    assert audit.continuation(s,'기간이 없는 질문',[answer])[0] is None


@pytest.mark.parametrize('fields',[{}, {'feasibility_mode':'conditional_feasibility_v1'}])
def test_range_ending_in_36_months_is_not_mistaken_for_a_six_month_limitation(fields):
    s=state(fields,'평가할 연수(1~3년),1~36개월 또는 실제 시작·종료일을 알려주세요.')
    assert audit.continuation(s,'기간이 없는 질문',[])[0]=='1년 동안 검토합니다.'


@pytest.mark.parametrize('fields',[dict(period_months=6),dict(years=2),dict(calendar_end='2027-04-30'),dict(calendar_recheck='기간이 모호합니다')])
def test_an_explicit_or_ambiguous_calendar_period_is_not_replaced_with_a_hypothetical_year(fields):
    s=state(dict(calendar_mode='execution_v1',**fields),'평가할 연수와 원래 평가창을 확인하세요.')
    assert audit.continuation(s,'명시한 기간의 질문',[])[0] is None


def test_legacy_unsupported_period_prompt_is_still_not_accepted_as_a_scope_change():
    s=state({},'6개월을1년으로 줄여 계산할 수 없습니다.')
    assert audit.continuation(s,'원래6개월 질문',[])[0] is None


def test_typed_budget_recheck_can_add_hypothetical_budget_without_changing_an_explicit_calendar():
    s=state(dict(calendar_mode='execution_v1',period_months=6),'공공지원 합계 예산의 한도를 알려주세요.')
    s['pending_recheck']=dict(keys=['budget_million'],prompt=s['clarification']['prompt'],origin='model_missing_input')
    answer,reason=audit.continuation(s,'6개월 정책 질문',[])
    assert answer=='공공지원금 합계 예산1억원' and '가상 조건' in reason
    assert audit.continuation(s,'6개월 정책 질문',[answer])[0] is None
    s['fields']['budget_million']=50
    assert audit.continuation(s,'원문에 예산을 이미 지정한 질문',[])[0] is None


def test_an_invalid_explicit_negative_budget_is_not_replaced_by_a_hypothetical_one():
    s=state({},'총지출 예산: 허용 범위(0~1e+12)를 벗어났습니다. 의도한 값을 다시 알려주세요.')
    s['pending_recheck']=dict(keys=['budget_million'],prompt=s['clarification']['prompt'])
    assert audit.continuation(s,'예산을 -3억원으로 입력했는데 이 조건으로 최적안을 계산해주세요.',[])[0] is None
