from copy import deepcopy

import pytest

from clicomap.assistant.pathway_intake import merge,apply
from clicomap.assistant.pathway_financing import PRESETS
from clicomap.planning.pathway_service import assess,validate
from pathway_support import policy,request

MONTHLY=list(PRESETS)[0]
TOTAL=list(PRESETS)[2]
GRANTS='국비는2026년10월에6만원 교부. 구비는2026년11월에4만원 교부. 국비는전체 기간 이월 가능. 구비는전체 기간 이월 가능.'


def draft(timing=MONTHLY):
    d=merge({},'국비60% 구비40% 의무 매칭. '+GRANTS)
    d=merge(d,timing)
    return merge(d,'모든 재원은 설치비와 운영비 모두 사용 가능')


def physical(price=50000):
    return request(2,start='2026-10',budget_krw=[60000,40000],discount_rate=0,
      policies=[policy(2,id='facility',pool='facility',capacity=[2,2],stock=2,capex_krw=[price,price],
        opex_krw=[0,0],life_months=2,effects_annual_kg={'one':{'NOx':120.}})])


def test_declared_source_clocks_and_matching_timing_change_optimal_installation():
    a=apply(physical(),draft());b=apply(physical(),draft(TOTAL))
    assert a['schema']==b['schema']==4 and not draft()['literal_issues']
    assert a['budget_krw']==b['budget_krw']==[60000,40000]
    monthly,total=assess(a),assess(b);validate(monthly);validate(total)
    assert monthly['orders']['facility']==[0,2]
    assert total['orders']['facility']==[1,1]
    assert monthly['nominal_spend_krw']==total['nominal_spend_krw']==100000
    assert total['totals']['NOx']['low_kg']>monthly['totals']['NOx']['low_kg']
    for doc in (monthly,total):
        assert all(x['status'] in ('pass','not_applicable_zero_cost') for x in doc['matching_ledger'])
        payments={fid:sum(x['payment_krw'] for x in doc['fund_ledger'] if x['fund']==fid) for fid in ('source_national','source_district')}
        assert payments==pytest.approx({'source_national':60000,'source_district':40000})
    assert apply(a,draft())==a


def test_minimum_actual_payments_report_integer_shortfall_instead_of_claiming_full_execution():
    d=merge(draft(),'전체 재원은2026년10월부터2026년11월까지 최소10만원 집행')
    out=assess(apply(physical(60000),d));validate(out)
    assert out['status']=='diagnostic_no_feasible_plan'
    assert out['nominal_spend_krw']==60000
    assert out['minimum_spend_ledger'][0]['shortfall_krw']==pytest.approx(40000)
    assert out['unpaid_expense_krw']==0


@pytest.mark.parametrize('bad',['국비-60%','국비120%','국비60% 국비70% 국비60%','국비는약60%','국비60~70%','국비60%정도'])
def test_bad_percentage_never_reuses_old_value_and_only_explicit_correction_clears_it(bad):
    d=merge(draft(),bad)
    assert d['literal_issues']
    d=merge(d,'구비는전체 기간 이월 가능')
    assert d['literal_issues']
    forged=deepcopy(d);forged['literal_issues']={}
    with pytest.raises(ValueError):apply(physical(),forged)
    fixed=merge(d,'국비60%')
    assert not fixed['literal_issues'] and apply(physical(),fixed)['schema']==4


def test_incomplete_ratio_cost_scope_or_window_cannot_be_guessed():
    d=merge({},'국비60% 구비40% '+GRANTS)
    assert 'source_funding:matching' in d['literal_issues']
    d=merge(d,MONTHLY)
    assert 'source_funding:components:national' in d['literal_issues']
    d=merge(d,'모든 재원은 설치비와 운영비 모두 사용 가능')
    assert not d['literal_issues']
    d=merge(d,'매칭 적용기간은2026년13월부터2026년11월까지')
    assert d['literal_issues']
    d=merge(d,'매칭 적용기간은2026년10월부터2026년11월까지')
    assert not d['literal_issues']
    outside=merge(d,'매칭 적용기간은2026년10월부터2026년12월까지')
    with pytest.raises(ValueError,match='평가 기간 밖'):apply(physical(),outside)


def test_financing_upgrade_preserves_existing_assets_and_vintage_response_profiles():
    from clicomap.planning.policy_pathways_v5 import wrap
    base=physical();base['policies'][0]['existing']=[dict(quantity=1,age_months=1,activity_used=0)]
    base['policies'][0]['stock']=1
    p=[dict(policy='facility',from_month=0,lag_months=1,ramp_months=2.,basis='합성 신규 발주 반응')]
    r=wrap(base,p);out=apply(r,draft())
    assert r['schema']==5 and r['base_schema']==1
    assert out['schema']==5 and out['base_schema']==4 and out['cohort_response']==p
    assert out['policies'][0]['existing']==r['policies'][0]['existing']
    assert apply(out,draft())==out


def test_independent_fund_component_restriction_is_enforced_without_matching():
    d=merge({},'매칭 없음. '+GRANTS)
    d=merge(d,'국비는설치비만 사용 가능')
    r=apply(physical(),d)
    assert r['schema']==4 and not r['financing']['matching']
    assert r['financing']['eligible_components']['source_national']==['capex']


def test_explicit_minimum_replaces_full_spending_only_after_scope_confirmation():
    d=merge(draft(),'연말까지 전액 집행')
    d=merge(d,'전체 재원은2026년10월부터2026년11월까지 최소8만원 집행')
    assert 'source_funding:spending' in d['literal_issues']
    d=merge(d,'전액 집행 의무 대신 최소 집행')
    assert not d['literal_issues']
    assert apply(physical(),d)['financing']['minimum_spend'][0]['minimum_krw']==80000


def test_candidate_only_selection_survives_later_funding_clauses():
    from clicomap.assistant.pathway_conversation import public_focus
    d={'public_focus':'both'}
    assert public_focus(d,'버스는 제외하고 보일러만 해줘')=='boiler'
    assert public_focus({'public_focus':'boiler'},'버스와 보일러 모두 매칭 대상')=='boiler'
    assert public_focus(d,'버스 효과지연6개월')=='both'


def test_matching_costs_are_not_inferred_from_separate_fund_usage_clauses():
    text='국비60% 구비40% 의무매칭. 모든 정책별 매월 설치비만 매칭. 모든 재원은 설치비와 운영비 모두 사용 가능.'
    d=merge({},text)
    state=d['source_funding']
    assert not state['entry_issues']
    assert state['matching_definition']['components']==['capex']
    assert state['component_eligibility']['national']==['capex','variable_opex','fixed_opex']
    d=merge(d,'기간 합계 지급액 기준')
    assert d['source_funding']['matching_definition']['timing']=='window_total'
