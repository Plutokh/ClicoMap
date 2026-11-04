from copy import deepcopy
import pytest
from funding_support import fund,two
from pathway_support import request
from clicomap.planning import policy_pathways as v1
from clicomap.planning import policy_pathways_v2 as v2
from clicomap.planning import policy_pathways_v3 as v3
from clicomap.planning.pathway_service import assess,validate


def check_accounting(d):
    byid={f['id']:f for f in d['request']['funds']}
    for fid,f in byid.items():
        cash=0.
        for row in [x for x in d['fund_ledger'] if x['fund']==fid]:
            cash+=row['grant_krw']-row['payment_krw']-row['expired_krw']
            assert row['cash_krw']==pytest.approx(cash,abs=1e-6)
            assert cash>=-1e-6
    for t,m in enumerate(d['monthly']):
        rows=[x for x in d['fund_ledger'] if x['month_index']==t]
        assert sum(x['payment_krw'] for x in rows)+m['unfunded_spend_krw']==pytest.approx(m['spend_krw'],abs=1e-6)
        assert sum(x['cash_krw'] for x in rows)==pytest.approx(m['cash_krw'])
        for p in d['request']['policies']:
            assert sum(x['payment_krw'] for x in rows if x['policy']==p['id'])<=d['policy_monthly_spend_krw'][p['id']][t]+1e-6


def test_unused_earmarked_money_cannot_finance_another_policy_next_period():
    r=two();before=deepcopy(r);d=assess(r)
    assert r==before and d['orders']=={'a':[2,2],'b':[0,0]}
    assert d['nominal_spend_krw']==40 and d['totals']['NOx']['low_kg']==60
    assert d['monthly'][-1]['cash_krw']==10 and not d['violations']
    assert next(x for x in d['fund_ledger'] if x['fund']=='b' and x['month_index']==1)['cash_krw']==10
    pooled=v2.assess(v3._legacy(r))
    assert pooled['nominal_spend_krw']==50 and pooled['totals']['NOx']['low_kg']==80
    check_accounting(d);assert validate(d)==d


def test_earliest_expiring_shared_money_is_used_before_long_lived_restricted_money():
    r=two(mode='evaluate',budget_krw=[20,0])
    for p in r['policies']:p['orders']=[1,1] if p['id']=='a' else [0,0]
    r['funds']=[fund('a',[10,0],'a'),fund('shared',[10,0],expiry=[0])]
    d=assess(r);assert not d['violations'] and d['unpaid_expense_krw']==0
    payments={(x['fund'],x['month_index']):x['payment_krw'] for x in d['fund_ledger']}
    assert payments=={('a',0):0.,('a',1):10.,('shared',0):10.,('shared',1):0.}
    check_accounting(d)


def test_expiry_and_policy_eligibility_both_change_feasible_installations():
    r=two(budget_krw=[10,0]);r['funds']=[fund('a',[10,0],'a',expiry=[0])]
    r['policies'][0]['capacity']=[0,3]
    assert assess(r)['orders']['a']==[0,0]
    r['funds'][0]['expiry_months']=[];d=assess(r)
    assert d['orders']['a']==[0,1] and d['monthly'][0]['cash_krw']==10
    check_accounting(d)


def test_fixed_schedule_reports_unpaid_cost_instead_of_borrowing_future_grants():
    r=two(mode='evaluate',budget_krw=[0,10]);r['funds']=[fund('shared',[0,10])]
    for p in r['policies']:p['orders']=[1,0] if p['id']=='a' else [0,0]
    d=assess(r)
    assert d['status']=='specified_plan_violates_constraints' and d['unpaid_expense_krw']==10
    assert d['monthly'][0]['cash_krw']==0 and d['monthly'][0]['unfunded_spend_krw']==10
    assert d['monthly'][1]['cash_krw']==10 and all(x['payment_krw']==0 for x in d['fund_ledger'])
    check_accounting(d)


def test_budget_total_must_equal_accounts_and_unknown_policy_is_rejected():
    r=two();r['funds'][0]['grants_krw'][0]+=10
    with pytest.raises(ValueError,match='합계'):assess(r)
    r=two();r['funds'][0]['policy']='unknown'
    with pytest.raises(ValueError,match='해당하는 정책'):assess(r)


def test_old_engines_replay_unchanged_and_new_ledger_detects_tampering():
    r=request();one=v1.assess(r);two_doc=v2.assess(v2.promote(r))
    assert assess(r)==one and validate(one)==one
    assert assess(two_doc['request'])==two_doc and validate(two_doc)==two_doc
    d=assess(two());d['fund_ledger'][0]['payment_krw']+=1
    with pytest.raises(ValueError,match='변경'):validate(d)


def test_scoped_performance_rule_preserves_other_funds_and_past_payments():
    r=two(4)
    r['rules']=[dict(fund='shared',at_month=0,from_month=2,indicator='uptake',operator='lt',threshold=50.,budget_multiplier=0.)]
    r['observations']=[dict(month=0,indicator='uptake',value=40.,basis='scenario',source='합성 미래 가정')]
    cut=assess(r);r['observations'][0]['value']=80.;uncut=assess(r)
    assert [m['budget_krw'] for m in cut['monthly']]==[20,0,10,0]
    assert [m['budget_krw'] for m in uncut['monthly']]==[20,0,20,0]
    assert cut['orders']['a'][0]==uncut['orders']['a'][0]
    assert [x for x in cut['fund_ledger'] if x['month_index']==0]==[x for x in uncut['fund_ledger'] if x['month_index']==0]
    assert [x['grant_krw'] for x in cut['fund_ledger'] if x['fund']=='b']==[10,0,10,0]
    assert cut['branch_events'][0]['fund']=='shared' and cut['branch_events'][0]['basis']=='scenario'
    check_accounting(cut);check_accounting(uncut)


def test_future_rule_without_account_scope_is_a_question_not_a_global_cut():
    r=two(4);r['rules']=[dict(at_month=0,from_month=2,indicator='uptake',operator='lt',threshold=50.,budget_multiplier=.5)]
    with pytest.raises(ValueError,match='재원 계정'):assess(r)


def test_confirmed_past_requires_and_preserves_explicit_account_payments():
    r=two(mode='evaluate',budget_krw=[20,0]);r['funds']=[fund('a',[10,0],'a'),fund('shared',[10,0])]
    r['frozen_months']=1
    for p in r['policies']:p['orders']=[1,1] if p['id']=='a' else [0,0]
    with pytest.raises(ValueError,match='계정별 지급 내역'):assess(r)
    r['funds'][0]['fixed_payments_krw'][0]=0;r['funds'][1]['fixed_payments_krw'][0]=10
    d=assess(r);check_accounting(d)
    assert next(x for x in d['fund_ledger'] if x['fund']=='shared' and x['month_index']==0)['payment_krw']==10
    assert next(x for x in d['fund_ledger'] if x['fund']=='a' and x['month_index']==1)['payment_krw']==10


def test_future_funding_failure_keeps_committed_orders_and_shows_unpaid_maintenance():
    from pathway_support import policy
    r=v3.promote(request(4,policies=[policy(4,capacity=[1,0,0,0],capex_krw=[10]*4,opex_krw=[2]*4,life_months=4)],budget_krw=[14,0,4,0],discount_rate=0))
    r['rules']=[dict(fund='shared',at_month=0,from_month=2,indicator='test',operator='lt',threshold=50.,budget_multiplier=0.)]
    r['observations']=[dict(month=0,indicator='test',value=10.,basis='scenario',source='합성 미래 가정')]
    d=assess(r)
    assert d['status']=='diagnostic_no_feasible_plan' and d['orders']['facility'][0]==1
    assert d['unpaid_expense_krw']==pytest.approx(4,abs=.01)
    assert d['solver']['stages'][-1]['fixed_account_payments'][0]==[12.]
    check_accounting(d)


@pytest.mark.parametrize('cap_units',[1,2])
@pytest.mark.parametrize('mode',['max_reduction','min_cost'])
def test_small_account_model_matches_independent_exhaustive_schedules(cap_units,mode):
    from itertools import product
    r=two(mode=mode,budget_krw=[20,10]);r['funds']=[fund('a',[10,0],'a'),fund('shared',[10,10],expiry=[0])]
    for p,low in zip(r['policies'],[60.,48.]):
        p.update(stock=2,capacity=[2,2],effects_annual_kg={'low':{'NOx':low},'high':{'NOx':2*low}})
    r['policy_spend_limits']=[dict(policy='a',from_month=0,through_month=1,ceiling_krw=cap_units*10,basis='합성 상한')]
    if mode=='min_cost':r['targets']=[dict(month=1,species='NOx',minimum_kg=20.,kind='cumulative')]
    feasible=[]
    for a0,a1,b0,b1 in product(range(3),repeat=4):
        if a0+a1>min(2,cap_units) or b0+b1>2:continue
        possible=False
        # Enumerate restricted payments in units of10won, without using the
        # model's matrix builder, optimiser, or cohort simulation.
        for use0,use1 in product(range(2),repeat=2):
            if use0>a0 or use1>a1 or use0+use1>1:continue
            common0=a0+b0-use0;common1=a1+b1-use1
            if common0<=1 and common1<=1:possible=True
        if not possible:continue
        effect=10*a0+5*a1+8*b0+4*b1;cost=10*(a0+a1+b0+b1)
        if mode=='min_cost' and effect<20:continue
        feasible.append((effect,cost))
    d=assess(r);check_accounting(d)
    if mode=='max_reduction':assert d['totals']['NOx']['low_kg']==max(x[0] for x in feasible)
    else:assert d['nominal_spend_krw']==min(x[1] for x in feasible)


def test_future_cut_cannot_retroactively_swap_equal_cost_past_policy_mix():
    from pathway_support import policy
    a=policy(3,id='a',name='a',pool='a',stock=2,capacity=[2,0,2],capex_krw=[10]*3,opex_krw=[0]*3,life_months=1,effects_annual_kg={'one':{'NOx':120.}})
    b=policy(3,id='b',name='b',pool='b',stock=1,capacity=[1,0,1],capex_krw=[20]*3,opex_krw=[0]*3,life_months=3,effects_annual_kg={'one':{'NOx':60.}})
    r=v3.promote(request(3,policies=[a,b],budget_krw=[20,0,20],discount_rate=0))
    r['rules']=[dict(fund='shared',at_month=0,from_month=2,indicator='test',operator='lt',threshold=50.,budget_multiplier=0.)]
    r['observations']=[dict(month=0,indicator='test',value=0.,basis='scenario',source='합성 미래 예산 삭감 가정')]
    d=assess(r)
    # Before seeing a cut, long-lived B now + short-lived A later gives35kg;
    # two A now + B later gives25kg. After the cut, hindsight would switch the
    # already paid20won from B to two A, illegally raising15kg to20kg.
    assert d['solver']['stages'][-1]['fixed_prefix']=={'a':[0],'b':[1]}
    assert d['orders']['a'][0]==0 and d['orders']['b'][0]==1
    assert d['totals']['NOx']['low_kg']==15
    check_accounting(d)
