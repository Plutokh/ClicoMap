from copy import deepcopy
import json
import pytest
from compound_pathway_support import BASE,CASES,ask
from clicomap.assistant.pathway_edits import PUBLIC
from clicomap.assistant.pathway_funds import CARRY,EXPIRE
from clicomap.assistant.conversation import exports


def ready(mode=CARRY):
    s=ask(None,BASE+CASES['earmarks'])
    assert PUBLIC not in s['clarification']['choices'] and CARRY in s['clarification']['choices']
    s=ask(s,mode);assert PUBLIC in s['clarification']['choices'],s['clarification']
    return ask(s,PUBLIC)


def test_actual_earmark_question_becomes_account_constraints_after_timing_confirmation():
    s=ready();assert s['result'],s['clarification']
    r=s['result']['document']['request'];funds={f['id']:f for f in r['funds']}
    assert r['schema']==3 and r['budget_krw'][::12]==[100000000,200000000]
    assert funds['conversation_bus']['grants_krw'][0]==80000000
    assert funds['conversation_boiler']['grants_krw'][0]==20000000
    assert funds['shared']['grants_krw'][::12]==[0,200000000]
    assert sum(sum(f['grants_krw']) for f in r['funds'])==300000000
    assert '재원 계정' in s['result']['tables'] and all(not f['expiry_months'] for f in r['funds'])
    saved=exports(s['result']);assert json.loads(saved['json'])==s['result'] and '계정별 월 원장' in saved['html']


def test_unused_restricted_balance_is_kept_or_expired_as_confirmed():
    carried=ready()['result']['document'];expired=ready(EXPIRE)['result']['document']
    assert carried['unpaid_expense_krw']<.01 and expired['unpaid_expense_krw']<.01
    assert all(f['expiry_months']==[11,23] for f in expired['request']['funds'] if f['policy'])
    for row in expired['fund_ledger']:
        if row['policy'] and row['month_index'] in (11,23):assert row['cash_krw']==pytest.approx(0,abs=.01)
    assert sum(x['expired_krw'] for x in expired['fund_ledger'])>0


def test_unrelated_reply_does_not_silently_select_carryover():
    s=ask(None,BASE+CASES['earmarks']);s=ask(s,'버스 효과 지연6개월')
    assert not s['result'] and CARRY in s['clarification']['choices']
    s=ask(s,CARRY);s=ask(s,PUBLIC);assert s['result'],s['clarification']
    assert next(p for p in s['result']['document']['request']['policies'] if p['id']=='bus')['lag_months']==6


def test_cost_and_duty_followups_preserve_accounts_and_past_result():
    s=ready();before=deepcopy(s['result']);funds=deepcopy(before['document']['request']['funds'])
    s=ask(s,'버스 전체 기간 대당 월 고정 관리비1만원');assert s['result'],s['clarification']
    s=ask(s,'버스 매년6~8월 가동률0%');assert s['result'],s['clarification']
    assert s['result']['document']['request']['funds']==funds
    assert s['history'][0]['result']==before


def test_insufficient_shared_grant_cannot_be_filled_with_extra_income():
    s=ask(None,BASE+CASES['earmarks'].replace('8천만원','9천만원'));s=ask(s,CARRY);s=ask(s,PUBLIC)
    assert not s['result'] and '공통 재원이 전용 배정액보다 부족' in s['clarification']['prompt']


def test_scope_exclusion_does_not_leave_hidden_grants():
    s=ask(None,BASE+CASES['earmarks']);s=ask(s,'용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토');s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    assert not s['result']['document']['request'].get('funds') and '충족 판정에서 제외' in s['result']['summary']


def test_followup_grant_allocation_uses_existing_shared_money_and_keeps_other_accounts():
    s=ready();before=deepcopy(s['result'])
    s=ask(s,'기존 공통 재원에서 둘째해 버스 전용 교부금1억원을 배정');assert s['result'],s['clarification']
    funds={f['id']:f for f in s['result']['document']['request']['funds']}
    assert funds['shared']['grants_krw'][12]==100000000 and funds['conversation_bus']['grants_krw'][12]==100000000
    assert funds['conversation_boiler']['grants_krw']==before['document']['request']['funds'][2]['grants_krw']
    assert s['history'][-1]['result']==before


def test_excessive_followup_grant_is_correctable_without_changing_other_grants():
    s=ready();before=deepcopy(s['fields']['pathway_request'])
    s=ask(s,'기존 공통 재원에서 둘째해 버스 전용 교부금3억원을 배정')
    assert not s['result'] and s['fields']['pathway_request']==before
    s=ask(s,'기존 공통 재원에서 둘째해 버스 전용 교부금1억원을 배정');assert s['result'],s['clarification']
    assert sum(sum(f['grants_krw']) for f in s['result']['document']['request']['funds'])==300000000


def test_scoped_performance_chat_updates_common_account_not_restricted_grants():
    s=ready();s=ask(s,'2027년12월 참여율70%미만이면 2028년1월부터 공통 계정 예산50%, 2027년12월 참여율60%로 가정')
    assert s['result'],s['clarification']
    d=s['result']['document'];assert d['branch_events'][0]['fund']=='shared'
    assert d['monthly'][12]['budget_krw']==100000000
    assert next(f for f in d['request']['funds'] if f['id']=='conversation_boiler')['grants_krw'][0]==20000000
    s=ask(s,'2027년12월 참여율80%로 가정');assert s['result'],s['clarification']
    assert s['result']['document']['monthly'][12]['budget_krw']==200000000


def test_ambiguous_funding_change_asks_allocation_or_additional_income():
    from clicomap.assistant.pathway_funds import ALLOCATE,ADDITIONAL
    s=ready();pending=ask(s,'둘째해 버스 전용 교부금1억원')
    assert not pending['result'] and {ALLOCATE,ADDITIONAL}<=set(pending['clarification']['choices'])
    allocated=ask(pending,ALLOCATE);added=ask(pending,ADDITIONAL)
    assert allocated['result'],allocated['clarification']
    assert added['result'],added['clarification']
    assert sum(allocated['result']['document']['request']['budget_krw'])==300000000
    assert sum(added['result']['document']['request']['budget_krw'])==400000000
    assert '둘째해 버스 전용 교부금1억원' in added['result']['adapter_request']['question']
    af={f['id']:f for f in allocated['result']['document']['request']['funds']}
    bf={f['id']:f for f in added['result']['document']['request']['funds']}
    assert af['shared']['grants_krw'][12]==100000000 and bf['shared']['grants_krw'][12]==200000000
    cancelled=ask(pending,'재원 변경 취소');assert cancelled['result']==s['result']
    before=next(p for p in s['result']['document']['request']['policies'] if p['id']=='bus')['stock']
    assert next(p for p in added['result']['document']['request']['policies'] if p['id']=='bus')['stock']>before
    assert next(p for p in allocated['result']['document']['request']['policies'] if p['id']=='bus')['stock']==before


def test_private_cost_scope_and_full_spending_commitment_are_not_discarded():
    s=ask(None,BASE+CASES['earmarks']+' 전액 집행해줘.');s=ask(s,CARRY);s=ask(s,PUBLIC)
    assert not s['result'] and '반드시 집행' in s['clarification']['prompt']
    s=ask(s,'용도별 제약은 충족 판정에서 제외하고 합산 예산만 별도 검토')
    assert not s['result'] and '반드시 집행' in s['clarification']['prompt']
    s=ready();s=ask(s,'민간 부담으로 기존 공통 재원에서 둘째해 버스 전용 교부금1억원을 배정')
    assert not s['result'] and '공공지원금' in s['clarification']['prompt']


def test_additional_grants_refresh_only_derived_bounds_and_keep_declared_limits_and_calendar():
    from clicomap.assistant.pathway_edits import edit_request
    from clicomap.assistant.pathway_funds import apply
    r=ready()['result']['document']['request']
    r,_=edit_request(r,'버스 신규 적격 재고1대;매년1·3월만 버스 설치;보일러 월 설치 상한2대')
    changed=apply(r,[dict(field='fund_grant',policy='bus',year=1,amount=100000000,quote='둘째해 버스 추가 교부1억원')],True,source='additional')
    bus=next(p for p in changed['policies'] if p['id']=='bus');boiler=next(p for p in changed['policies'] if p['id']=='boiler')
    assert bus['stock']==1 and [i for i,v in enumerate(bus['capacity']) if v]==[0,2,12,14]
    assert max(bus['capacity'])==400000000//bus['capex_krw'][0]
    assert boiler['capacity']==[2]*24 and boiler['stock']==400000000//boiler['capex_krw'][0]


def test_explicit_additional_grant_in_first_question_changes_total_after_confirmation():
    s=ask(None,BASE+'첫해 버스 전용 교부금5천만원을 추가 교부로 총예산 증액해줘.');s=ask(s,CARRY);s=ask(s,PUBLIC)
    assert s['result'],s['clarification']
    r=s['result']['document']['request'];assert r['budget_krw'][0]==150000000 and sum(r['budget_krw'])==350000000
    assert next(f for f in r['funds'] if f['id']=='shared')['grants_krw'][0]==100000000


def test_pending_fund_confirmation_preview_still_shows_other_known_policy_conditions():
    from portfolio_support import resources
    from clicomap.planning.pathway_evidence import public_request
    from clicomap.assistant.pathway_intake import apply
    s=ask(None,BASE+CASES['earmarks']+' 버스 효과 지연6개월.')
    r=apply(public_request(resources(),'11680','2027-01',[100000000,200000000]),s['fields']['pathway_draft'],preview=True)
    assert next(p for p in r['policies'] if p['id']=='bus')['lag_months']==6
    assert 'fund_confirmation' in s['fields']['pathway_draft']['literal_issues']


@pytest.mark.parametrize('text',['둘째해 버스 전용 교부금 약1억원','둘째해 버스 전용 교부금1억원 정도','둘째해 버스 전용 교부금1~2억원'])
def test_uncertain_or_unparsed_grants_do_not_fall_back_to_old_calculation(text):
    s=ready();before=deepcopy(s['fields']['pathway_request']);s=ask(s,text)
    assert not s['result'] and s['fields']['pathway_request']==before
    assert '금액' in s['clarification']['prompt']
    s=ask(s,'기존 공통 재원에서 둘째해 버스 전용 교부금1억원을 배정')
    assert s['result'],s['clarification']
    assert sum(s['result']['document']['request']['budget_krw'])==300000000
