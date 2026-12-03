from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import PUBLIC
from clicomap.assistant.pathway_intake import merge,apply
from clicomap.assistant.pathway_source_funds import apply as apply_source_funds
from clicomap.planning.pathway_service import assess,validate
from fiscal_support import resources
from pathway_support import request
from pathway_support import policy

QUESTION='서울 강남구에서 2027년1월부터 보일러 지원을3년간 첫해5천만원, 둘째해0원, 셋째해0원으로 해줘. 국비3천만원과 구비2천만원이고 연말까지 집행해야 해.'


def ask(state,text):return respond(state,text,resources(),today='2026-11-04')


def source_draft():
    d=merge({},'국비6만원과 구비4만원이고 연말까지 집행해야 해.')
    return merge(d,'재원별 매칭비율 없음. 전액 집행 의무 없음. 국비는2026년10월에6만원 교부. 구비는2026년10월에4만원 교부. 국비는2026년12월 잔액 소멸. 구비는전체 기간 이월 가능.')


def test_complete_annual_budgets_cannot_bypass_unresolved_source_and_spending_conditions():
    s=ask(None,QUESTION)
    d=s['fields']['pathway_draft']
    assert d['source_funding']['amounts_krw']==dict(national=30_000_000,district=20_000_000)
    assert 'source_funding:spending' in d['literal_issues']
    s=ask(s,PUBLIC)
    assert not s['result'] and s['fields']['pathway_draft']['source_funding']['amounts_krw']==d['source_funding']['amounts_krw']
    with pytest.raises(ValueError,match='매칭'):calculate(s,request())


def test_expiry_alone_does_not_mean_mandatory_spending_was_satisfied():
    d=merge({},'국비6만원과 구비4만원이고 연말까지 집행해야 해.')
    d=merge(d,'재원별 매칭비율 없음. 국비는2026년10월에6만원 교부. 구비는2026년10월에4만원 교부. 국비는2026년12월 잔액 소멸. 구비는전체 기간 이월 가능.')
    assert set(d['literal_issues'])=={'source_funding:spending'}
    d=merge(d,'전액 집행 의무 없음')
    assert not d['literal_issues']


def test_independent_sources_become_accounts_with_calendar_expiry_and_no_extra_money():
    d=source_draft();assert not d['literal_issues']
    r=apply(request(4,start='2026-10',budget_krw=[100_000,0,0,0]),d)
    assert r['schema']==3 and [f['name'] for f in r['funds']]==['국비','구비']
    assert r['budget_krw']==[100_000,0,0,0]
    assert r['funds'][0]['grants_krw']==[60_000,0,0,0] and r['funds'][0]['expiry_months']==[2]
    assert r['funds'][1]['grants_krw']==[40_000,0,0,0] and r['funds'][1]['expiry_months']==[]
    assert {f['policy'] for f in r['funds']}=={'facility'}
    assert apply_source_funds(r,d)==r
    assert 'carryover' not in d['literal_operations']
    doc=assess(r);validate(doc)
    assert doc['schema']==3 and len(doc['fund_ledger'])==8
    for fund in r['funds']:
        rows=[x for x in doc['fund_ledger'] if x['fund']==fund['id']]
        assert sum(x['grant_krw'] for x in rows)==sum(fund['grants_krw'])
        assert sum(x['payment_krw']+x['expired_krw'] for x in rows)+rows[-1]['cash_krw']==pytest.approx(sum(fund['grants_krw']))


def test_declared_zero_source_does_not_require_an_expiry_month():
    draft=merge({},'재원별 매칭비율 없음. 국비 0원, 구비 10만원. 구비는2026년10월에10만원 교부. 구비는전체 기간 이월 가능.')
    assert draft['source_funding']['amounts_krw']==dict(national=0,district=100_000)
    assert not draft['literal_issues']
    plan=apply(request(4,start='2026-10',budget_krw=[100_000,0,0,0]),draft)
    national=next(fund for fund in plan['funds'] if fund['id']=='source_national')
    assert national['grants_krw']==[0,0,0,0] and national['expiry_months']==[]
    assert apply_source_funds(plan,draft)==plan
    from clicomap.assistant.conversation import new_state

    state=new_state()
    state['fields']['pathway_draft']=draft
    form_request={**request(4,start='2026-10',budget_krw=[100_000,0,0,0]),'comparisons':[]}
    result=calculate(state,form_request)
    assert result['result']['kind']=='pathway'
    assert result['fields']['pathway_request']['comparisons']==[]


def test_independent_district_grants_can_list_years_under_one_source():
    draft=merge({},'국비 0원. 구비는 전체 기간 이월 가능. 구비는 2027년 1월 1억원, 2028년 1월 2억원, 2029년 1월 3억원 교부입니다. 매칭 없이 각각 지출할 수 있는 독립 재원입니다.')
    source=draft['source_funding']
    assert source['mode']=='independent' and not source['shares']
    assert source['grants']['district']=={'2027-01':100_000_000,'2028-01':200_000_000,'2029-01':300_000_000}
    assert not draft['literal_issues']


def test_required_matching_shares_remain_pending_even_with_all_grant_dates():
    d=source_draft();d=merge(d,'모든 사업은 국비60%와 구비40%를 매칭해야 해.')
    assert d['source_funding']['shares']==dict(national=60.,district=40.)
    assert 'source_funding:matching' in d['literal_issues']
    d=merge(d,'재원별 매칭비율 없음')
    assert 'source_funding:matching' in d['literal_issues']
    forged=deepcopy(d);forged['literal_issues']={}
    with pytest.raises(ValueError,match='필수 매칭'):apply(request(4),forged)


def test_source_grants_must_match_monthly_budget_not_only_total():
    d=source_draft()
    with pytest.raises(ValueError,match='월 교부액 합계'):apply(request(4,start='2026-10',budget_krw=[0,100_000,0,0]),d)
    with pytest.raises(ValueError,match='교부액과 평가 기간'):apply(request(4,start='2027-01',budget_krw=[100_000,0,0,0]),d)


@pytest.mark.parametrize('bad',[
    '국비는2026년10월에-6만원 교부',
    '국비는2026년10월에1만원 교부. 국비는2026년10월에2만원 교부. 국비는2026년10월에1만원 교부.',
    '국비는2026년13월 잔액 소멸',
    '국비는2026년12월 잔액 소멸. 국비는전체 기간 이월 가능.',
])
def test_bad_followup_never_silently_reuses_previous_valid_financing(bad):
    d=merge(source_draft(),bad)
    assert any(k.startswith('source_funding:invalid:') for k in d['literal_issues'])
    d=merge(d,PUBLIC)
    assert any(k.startswith('source_funding:invalid:') for k in d['literal_issues'])
    with pytest.raises(ValueError):apply(request(4,start='2026-10',budget_krw=[100_000,0,0,0]),d)
    forged=deepcopy(d);forged['literal_issues']={}
    with pytest.raises(ValueError):apply(request(4,start='2026-10',budget_krw=[100_000,0,0,0]),forged)


def test_explicit_grant_totals_can_be_derived_and_invalid_month_reset_is_explicit():
    d=merge({},'매칭 없음. 국비는2027년1월에3만원 교부. 국비는2027년6월에3만원 교부. 국비는전체 기간 이월 가능.')
    assert d['source_funding']['amounts_krw']['national']==60_000 and not d['literal_issues']
    assert d['source_funding']['amount_basis']['national']=='sum_of_explicit_grants'
    d=merge(d,'국비는2027년13월에3만원 교부')
    assert d['literal_issues']
    d=merge(d,'국비 교부 일정을 초기화. 국비는2027년1월에6만원 교부.')
    assert not d['literal_issues'] and d['source_funding']['grants']['national']=={'2027-01':60_000}


def test_similar_words_do_not_create_funding_sources():
    assert 'source_funding' not in merge({},'구비서류와 임시비용도 확인해줘')


def test_public_policy_flow_can_resume_after_explicit_source_clock_confirmation():
    s=ask(None,QUESTION)
    s=ask(s,'재원별 매칭비율 없음. 전액 집행 의무 없음. 국비는2027년1월에3천만원 교부. 구비는2027년1월에2천만원 교부. 국비는2027년12월 잔액 소멸. 구비는전체 기간 이월 가능.')
    assert not s['fields']['pathway_draft']['literal_issues']
    s=ask(s,PUBLIC)
    assert s['result'],s.get('clarification')
    r=s['result']['document']['request']
    assert r['schema']==3 and {f['id'] for f in r['funds']}=={'source_national','source_district'}
    assert sum(r['budget_krw'])==50_000_000
    assert s['result']['document']['fund_ledger']


def test_multiple_candidates_require_explicit_source_eligibility_and_uploaded_plan_keeps_conditions():
    d=source_draft();r=request(4,start='2026-10',budget_krw=[100_000,0,0,0],policies=[policy(4,id='bus',pool='bus'),policy(4,id='boiler',pool='boiler')])
    with pytest.raises(ValueError,match='어느 후보'):apply(r,d)
    d=merge(d,'국비는보일러에만 사용 가능. 구비는모든 후보에 사용 가능.')
    checked=apply(r,d)
    assert {f['name']:f['policy'] for f in checked['funds']}=={'국비':'boiler','구비':None}
    state=dict(fields=dict(pathway_draft=d),messages=[],revision=0,history=[],question='합성 재원·대안')
    result=calculate(state,r)['result']
    assert result['document']['request']['funds']==checked['funds']
    bad=deepcopy(r);bad['budget_krw']=[0,100_000,0,0]
    with pytest.raises(ValueError,match='월 교부액 합계'):calculate(state,bad)
