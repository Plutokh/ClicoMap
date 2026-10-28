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
