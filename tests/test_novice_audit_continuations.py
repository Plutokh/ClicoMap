"""The evaluator may add missing context, never overwrite an explicit horizon."""
import importlib.util
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('novice_audit',Path(__file__).resolve().parents[1]/'scripts/evaluate_novice_policy_questions.py')
audit=importlib.util.module_from_spec(spec);spec.loader.exec_module(audit)


def state(fields,prompt):return dict(route='portfolio',fields=fields,clarification=dict(prompt=prompt,choices=[]))


def test_supported_month_range_in_a_missing_period_prompt_is_not_a_rejected_six_month_request():
    q='평가할 연수(1~3년),1~36개월 또는 실제 시작·종료일을 알려주세요.'
    s=state(dict(calendar_mode='execution_v1'),q)
    answer,reason=audit.continuation(s,'기간이 없는 질문',[])
    assert answer=='1년 동안 검토합니다.' and '가상 조건' in reason
    assert audit.continuation(s,'기간이 없는 질문',[answer])[0] is None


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
