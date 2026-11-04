from copy import deepcopy
import json
import math
from pathlib import Path

import pytest

from pathway_support import request,policy
from clicomap.planning.pathway_service import assess,validate,validate_request
from clicomap.planning.policy_pathways_v5 import wrap


def profile(pid='facility',start=0,lag=4,ramp=2.):
    return dict(policy=pid,from_month=start,lag_months=lag,ramp_months=ramp,basis='합성 사용자 시나리오 · 현장 관측 아님')


def base():
    r=request(mode='evaluate',budget_krw=[10**8]+[0]*23)
    r['policies']=[policy(lag_months=0,ramp_months=0,decay_annual=.12,
        existing=[dict(quantity=2,age_months=1,activity_used=0.)],orders=[1,2]+[0]*22,
        effects_annual_kg={'low':{'NOx':120.,'PM2.5':12.},'high':{'NOx':240.,'PM2.5':24.}})]
    return r


def test_all_four_pre_edit_full_ledgers_replay_exactly():
    path=Path(__file__).resolve().parents[1]/'data/cohort_scope/2026-11-05/legacy-before.json'
    for old in json.loads(path.read_text(encoding='utf-8'))['documents']:
        assert assess(old['request'])==old
        validate(old)
        p=old['request']['policies'][0]
        new=assess(wrap(old['request'],[profile(p['id'],lag=p['lag_months'],ramp=p['ramp_months'])]))
        for key,value in old.items():
            if key not in ('schema','model','request','conditions','seal'):assert new[key]==value,key


def test_monthly_non_linear_response_matches_independent_old_and_order_vintages():
    original=base();before=deepcopy(original);r=wrap(original,[profile()]);doc=assess(r)
    # Independent physical oracle: existing age advances; each new order starts
    # its own clock. No ambient/health response or field-derived effect claim.
    for month,row in enumerate(doc['monthly']):
        old=2*10*(1-.12)**((month+1)/12)
        new=0.
        for order,q in enumerate([1,2]):
            age=month-order
            if age>=4:new+=q*10*(1-math.exp(-(age-4+1)/2))*(1-.12)**(age/12)
        assert row['effects']['NOx']['known_low_kg']==pytest.approx(old+new)
        assert row['effects']['NOx']['known_high_kg']==pytest.approx(2*(old+new))
        assert row['effects']['PM2.5']['known_low_kg']==pytest.approx((old+new)/10)
    assert doc['nominal_spend_krw']==assess(original)['nominal_spend_krw']
    assert doc['tail_operation_krw']==assess(original)['tail_operation_krw']
    assert original==before
    assert doc['cohort_response_ledger'][0]['kind']=='existing'
    assert doc['cohort_response_ledger'][0]['lag_months']==0
    validate(doc)


def test_profiles_follow_order_month_not_commissioning_and_preserve_committed_effects():
    r=base();r['frozen_months']=2;r['policies'][0].update(lead_months=2,orders=[1,1,1]+[0]*21)
    old=assess(r);changed=assess(wrap(r,[profile(start=2,lag=6,ramp=0)]))
    assert changed['monthly'][:4]==old['monthly'][:4]
    assert changed['monthly'][4]['effects']['NOx']['known_low_kg']<old['monthly'][4]['effects']['NOx']['known_low_kg']
    assert changed['orders']==old['orders']
    assert [x['kind'] for x in changed['cohort_response_ledger']]==['existing','committed','new']
    assert changed['cohort_response_ledger'][1]['lag_months']==0


@pytest.mark.parametrize('update',[{'lag_months':True},{'lag_months':-1},{'ramp_months':float('nan')},{'from_month':24},{'policy':'absent'},{'basis':''}])
def test_profiles_reject_invalid_types_clocks_and_provenance(update):
    with pytest.raises(ValueError):wrap(base(),[{**profile(),**update}])


def test_unknown_effects_are_not_filled_and_old_schemas_reject_new_contract_fields():
    r=base();r['policies'][0]['effects_annual_kg']['low']['SOx']=None
    r['policies'][0]['effects_annual_kg']['high']['SOx']=None
    doc=assess(wrap(r,[profile()]));assert doc['totals']['SOx']['low_kg'] is None
    old=deepcopy(r);old['cohort_response']=[profile()]
    with pytest.raises(ValueError):validate_request(old)


def test_joint_source_constraints_use_existing_original_response_and_new_profiles():
    r=base();r['mode']='max_reduction';p=r['policies'][0];p.update(stock=2,capacity=[1]*24,orders=[None]*24)
    p['effects_annual_kg']={'low':{'NOx':120.},'high':{'NOx':120.}}
    r['source_limits']=[dict(pool=p['pool'],species='NOx',monthly_kg=[25.]*24)]
    doc=assess(wrap(r,[profile(lag=6,ramp=0)]))
    assert doc['status']=='conditional_plan'
    assert not doc['violations']
    assert all(x['effects']['NOx']['known_high_kg']<=25+1e-4 for x in doc['monthly'])
    assert doc['monthly'][0]['effects']['NOx']['known_low_kg']==pytest.approx(20*(.88)**(1/12))


def test_minimum_cost_chooses_two_delayed_units_over_one_fast_expensive_unit():
    n=4
    fast=policy(n,id='fast',name='빠른 설비',stock=4,capacity=[2]*n,capex_krw=[100]*n,opex_krw=[0]*n,
                effects_annual_kg={'one':{'NOx':120.}})
    slow=policy(n,id='slow',name='지연 설비',pool='other',stock=4,capacity=[2]*n,capex_krw=[40]*n,opex_krw=[0]*n,
                effects_annual_kg={'one':{'NOx':120.}})
    r=request(n,mode='min_cost',policies=[fast,slow],budget_krw=[1000]+[0]*3,discount_rate=0,
              targets=[dict(month=3,species='NOx',minimum_kg=35.,kind='cumulative')])
    doc=assess(wrap(r,[profile('slow',lag=2,ramp=0)]))
    assert doc['status']=='conditional_plan'
    assert doc['nominal_spend_krw']==80
    assert sum(doc['orders']['fast'])==0 and doc['orders']['slow']==[2,0,0,0]
    assert doc['targets'][0]['value_kg']==40


def test_v4_actual_matching_and_payment_timing_survive_response_wrapper_and_report():
    from funding_support import fund
    from clicomap.planning.policy_pathways_v3 import promote as accounts
    from clicomap.planning.financing_contracts import promote as financing
    from clicomap.reporting.policy_pathways import result,exports
    n=3;p=policy(n,stock=1,capacity=[1]*n,capex_krw=[100]*n,opex_krw=[0]*n,effects_annual_kg={'one':{'NOx':120.}})
    r=accounts(request(n,policies=[p],budget_krw=[100,100,0],discount_rate=0));r['funds']=[fund('national',[100,0,0]),fund('local',[0,100,0])]
    r=financing(r);r['financing']['matching']=[dict(policies=['facility'],components=['capex'],from_month=0,through_month=2,
        timing='monthly',scope='per_policy',cost_basis='each_component',shares={'national':.5,'local':.5},basis='합성 지급 매칭')]
    doc=assess(wrap(r,[profile(lag=1,ramp=0)]));validate(doc)
    assert doc['orders']['facility']==[0,1,0]
    assert doc['totals']['NOx']['low_kg']==10
    assert {fid:sum(row['payments'][fid] for row in doc['matching_ledger']) for fid in ('national','local')}==pytest.approx({'national':50.,'local':50.})
    out=result(doc,'합성 매칭·효과 시차 검토')
    assert '의무 매칭 검토' in out['tables'] and '발주 시점별 효과 조건' in out['tables']
    assert json.loads(exports(out)['json'])==out
