from copy import deepcopy
import json
import pytest
from compound_pathway_support import BASE,CASES,ask,ready
from clicomap.assistant.pathway_edits import PUBLIC
from clicomap.assistant.conversation import exports


def capped():
    s=ask(None,BASE+'첫해 버스 지출 상한8천만원, 보일러 지출 상한2천만원.');assert PUBLIC in s['clarification']['choices']
    return ask(s,PUBLIC)


def test_first_question_enforces_earmarks_instead_of_replacing_with_total_budget():
    s=capped();assert s['result'],s['clarification']
    d=s['result']['document'];r=d['request']
    assert r['schema']==2 and r['budget_krw'][::12]==[100000000,200000000]
    assert {(x['policy'],x['from_month'],x['through_month'],x['ceiling_krw']) for x in r['policy_spend_limits']}=={('bus',0,11,80000000),('boiler',0,11,20000000)}
    assert all(x['status']=='pass' for x in d['policy_spend_limits'])
    assert '정책별 지출 상한' in s['result']['tables'] and s['result']['model_version'].endswith('_v2')
    saved=exports(s['result']);assert json.loads(saved['json'])==s['result'] and '정책별 지출 상한' in saved['html']


@pytest.mark.parametrize('wording', [
    '네, 그 기준으로 계산해 주세요.',
    '공개 단가와 효과 계수로 계산해 주세요.',
])
def test_grounded_public_plan_confirmation_matches_clicking_the_offered_choice(monkeypatch, wording):
    from clicomap.assistant import provider
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.conversation_models import validate_result
    from compound_pathway_support import resources

    state = ask(None, BASE)
    expected = ask(state, PUBLIC)
    assert state['clarification']['choices'] == [PUBLIC] and expected['result']
    config = provider.Connection('https://api.groq.com/openai/v1', 'test-key', 'test-model')

    def accept(_instructions, payload, _schema, **_options):
        assert payload['question'] == wording and payload['offered_option'] == PUBLIC
        return {'accepted': True}

    monkeypatch.setattr(provider, 'request_json', accept)
    completed = respond(state, wording, resources(), today='2026-11-04', use_llm=True, config=config)
    validate_result(completed['result'])
    assert completed['extraction']['confirmed_choice'] == PUBLIC
    assert completed['messages'][-2]['content'] == wording
    assert completed['result']['document']['request'] == expected['result']['document']['request']


@pytest.mark.parametrize('wording', [
    '공개 단가와 효과 계수로 계산해도 될까요?',
    '공개 단가는 쓰지 말고 계산해 주세요.',
])
def test_question_or_prohibition_does_not_select_public_plan(monkeypatch, wording):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import confirmed_choice

    config = provider.Connection('https://api.groq.com/openai/v1', 'test-key', 'test-model')
    monkeypatch.setattr(provider, 'request_json', lambda *_args, **_options: pytest.fail('not consent'))
    assert confirmed_choice(ask(None, BASE), wording, config) is None


def test_cap_update_keeps_other_policy_limit_and_prior_analysis():
    s=capped();old=deepcopy(s['result'])
    s=ask(s,'첫해 버스 지출 상한4천만원')
    assert s['result'],s['clarification']
    limits={x['policy']:x for x in s['result']['document']['policy_spend_limits']}
    assert limits['bus']['ceiling_krw']==40000000 and limits['bus']['spend_krw']<=40000000
    assert limits['boiler']['ceiling_krw']==20000000
    assert s['history'][-1]['result']==old


def test_fixed_unit_cost_and_idle_months_keep_cost_and_emission_models_distinct():
    s=ready('different_lags');s=ask(s,'보일러 전체 기간 대당 월 고정 관리비1만원')
    assert s['result'],s['clarification']
    s=ask(s,'보일러 전체기간 가동률0%');assert s['result'],s['clarification']
    d=s['result']['document'];p=next(p for p in d['request']['policies'] if p['id']=='boiler')
    assert p['fixed_opex_krw']==[10000]*24 and p['duty']==[0.]*24
    # Existing bus response lag and per-policy configuration survive promotion.
    assert next(p for p in d['request']['policies'] if p['id']=='bus')['lag_months']==6
    assert all(m['operation_krw']==m['fixed_operation_krw']+m['variable_operation_krw'] for m in d['monthly'])


def test_missing_fiscal_period_is_sticky_and_full_correction_preserves_other_limits():
    s=capped();s=ask(s,'버스 예산3천만원')
    assert not s['result'] and '교부금인가요' in s['clarification']['prompt']
    s=ask(s,'보일러 전체기간 가동률50%')
    assert not s['result'] and '교부금인가요' in s['clarification']['prompt']
    s=ask(s,'첫해 버스 지출 상한3천만원')
    assert s['result'],s['clarification']
    assert next(p for p in s['result']['document']['request']['policies'] if p['id']=='boiler')['duty']==[1.]*24
    assert len(s['result']['document']['policy_spend_limits'])==2


def test_invalid_cost_can_be_replaced_or_cancelled_without_inventing_a_cost():
    s=capped();old=deepcopy(s['result'])
    pending=ask(s,'보일러 대당 월 고정 관리비-1만원')
    assert not pending['result'] and '0원 이상' in pending['clarification']['prompt']
    s=ask(pending,'보일러 대당 월 고정 관리비2만원');assert s['result'],s['clarification']
    assert next(p for p in s['result']['document']['request']['policies'] if p['id']=='boiler')['fixed_opex_krw']==[20000]*24
    s=ask(pending,'재정 변경 취소');assert s['result']==old


@pytest.mark.parametrize('extra',['첫해 버스 지출 상한3천만원하고 보일러 가동률50%','첫해 버스 지출 상한3천만원 그리고 첫해 총예산2억원'])
def test_followup_fiscal_change_never_swallows_another_unconfirmed_change(extra):
    s=capped();before=deepcopy(s['fields']['pathway_request']);s=ask(s,extra)
    assert not s['result'] and s['fields']['pathway_request']==before
    assert '다른 변경' in s['clarification']['prompt']
    s=ask(s,'첫해 버스 지출 상한2천만원');assert not s['result']
    s=ask(s,'재정 변경 취소');assert s['result']


def test_calendar_month_budget_is_not_misread_as_calendar_year_cap():
    s=ask(None,BASE+'2027년3월 버스 지출 상한3천만원')
    assert PUBLIC not in s['clarification']['choices'] and '월 조건을 연간 상한' in s['clarification']['prompt']


def test_shortening_or_extending_never_drops_existing_fiscal_periods():
    s=capped();s=ask(s,'둘째해 버스 지출 상한1억원');assert s['result']
    before=deepcopy(s['fields']['pathway_request'])
    s=ask(s,'평가기간1년');assert not s['result'] and '용도별 지출 상한' in s['clarification']['prompt']
    assert s['fields']['pathway_request']==before


def test_excluding_fiscal_constraint_is_truthful_and_does_not_leave_hidden_caps():
    s=ask(None,BASE+CASES['earmarks']);s=ask(s,'용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토');s=ask(s,PUBLIC)
    assert s['result'] and not s['result']['document']['request'].get('policy_spend_limits')
    assert '충족 판정에서 제외' in s['result']['summary']
    s=ask(s,'첫해 버스 지출 상한4천만원')
    assert s['result'] and '충족 판정에서 제외' in s['result']['summary']


def test_earmarked_revenue_cannot_be_passed_off_as_period_spending_caps():
    s=ask(None,BASE+CASES['earmarks'])
    assert PUBLIC not in s['clarification']['choices']
    assert 'fund_confirmation' in s['fields']['pathway_draft']['literal_issues']
    s=ask(s,'첫해 버스 지출 상한8천만원, 보일러 지출 상한2천만원')
    assert not s['result'] and 'fund_confirmation' in s['fields']['pathway_draft']['literal_issues']
    s=ask(s,PUBLIC);assert not s['result']


def test_private_operation_cost_is_not_silently_added_to_public_support_cost():
    s=capped();before=deepcopy(s['fields']['pathway_request'])
    s=ask(s,'민간 부담 보일러 전체 기간 대당 월 고정 관리비1만원')
    assert not s['result'] and '공공지원 지출' in s['clarification']['prompt']
    assert s['fields']['pathway_request']==before
