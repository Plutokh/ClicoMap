from copy import deepcopy

import pytest

from clicomap.planning import policy_pathways_v3 as v3
from clicomap.planning import policy_pathways_v4 as v4
from clicomap.planning.documents import fingerprint
from pathway_support import request,policy
from funding_support import fund


def declared(n=2,*,price=100,stock=2,capacity=2,national=None,local=None,mode='max_reduction',orders=None):
    national=[100,0] if national is None else national;local=[0,100] if local is None else local
    r=v3.promote(request(n,mode=mode,policies=[policy(n,stock=stock,capacity=[capacity]*n,capex_krw=[price]*n,
        opex_krw=[0]*n,orders=orders or [None]*n,effects_annual_kg={'one':{'NOx':120.}})],
        budget_krw=[a+b for a,b in zip(national,local)],discount_rate=0))
    r['funds']=[fund('national',national),fund('local',local)]
    return v3.validate_request(r)


def matching(r,*,timing='monthly',components=None,shares=None):
    return dict(policies=['facility'],components=components or ['capex'],from_month=0,through_month=r['months']-1,
        timing=timing,scope='per_policy',cost_basis='each_component',shares=shares or {'national':.5,'local':.5},basis='합성 의무 비율 · 실제 사업규정 아님')


def test_delayed_matching_changes_timing_and_expiry_changes_feasible_quantity():
    old=declared();base=v3.assess(old);r=v4.promote(old);r['financing']['matching']=[matching(r)]
    out=v4.assess(r);v4.validate(out)
    assert base['orders']['facility']==[1,1] and out['orders']['facility']==[0,2]
    assert out['totals']['NOx']['low_kg']<base['totals']['NOx']['low_kg']
    r['funds'][0]['expiry_months']=[0]
    out=v4.assess(r)
    assert out['orders']['facility']==[0,0] and sum(x['expired_krw'] for x in out['fund_ledger'])==pytest.approx(100)


def test_window_total_matching_is_distinct_from_monthly_matching():
    r=v4.promote(declared());r['financing']['matching']=[matching(r,timing='window_total')]
    out=v4.assess(r)
    assert out['orders']['facility']==[1,1]
    assert out['matching_ledger'][0]['payments']=={'national':100.,'local':100.}


def test_cost_specific_matching_respects_fixed_maintenance_at_zero_duty():
    old=declared(stock=1,national=[100,0],local=[10,30],mode='evaluate',orders=[1,0])
    p=old['policies'][0];p['duty']=[0,1];p['opex_krw']=[20,20];p['fixed_opex_krw']=[10,10]
    r=v4.promote(old)
    r['financing']['eligible_components']={'national':['capex'],'local':['variable_opex','fixed_opex']}
    r['financing']['matching']=[matching(r,shares={'national':1.}),matching(r,components=['variable_opex','fixed_opex'],shares={'local':1.})]
    out=v4.assess(r);v4.validate(out)
    assert out['nominal_spend_krw']==140 and out['unpaid_expense_krw']==0
    payments={(row['fund'],row['component']):sum(x['payment_krw'] for x in out['allocation_ledger'] if (x['fund'],x['component'])==(row['fund'],row['component'])) for row in out['allocation_ledger']}
    assert payments==pytest.approx({('national','capex'):100.,('local','variable_opex'):20.,('local','fixed_opex'):20.},abs=.01)


def test_unpayable_matching_does_not_spend_other_fund_as_if_matched():
    r=v4.promote(declared(national=[100,0],local=[0,0],mode='evaluate',orders=[1,0]))
    r['financing']['matching']=[matching(r)]
    out=v4.assess(r)
    assert out['unpaid_expense_krw']==pytest.approx(100)
    assert sum(x['payment_krw'] for x in out['fund_ledger'])==pytest.approx(0)
    assert out['status']=='specified_plan_violates_constraints'


def test_indivisible_units_report_closest_funded_minimum_shortfall():
    r=v4.promote(declared(n=1,price=60,stock=10,capacity=10,national=[100],local=[0]))
    r['financing']['minimum_spend']=[dict(fund=None,from_month=0,through_month=0,minimum_krw=100,basis='합성 당월 지급 의무')]
    out=v4.assess(r);v4.validate(out)
    assert out['status']=='diagnostic_no_feasible_plan' and out['solver']['minimum_relaxed']
    assert out['orders']['facility']==[1] and out['nominal_spend_krw']==60
    assert out['minimum_spend_ledger'][0]['shortfall_krw']==pytest.approx(40)
    assert out['unpaid_expense_krw']==0


def test_empty_financing_preserves_old_quantities_and_aggregate_cash():
    old=declared(capacity=1);a=v3.assess(old);b=v4.assess(v4.promote(old))
    assert a['orders']==b['orders'] and a['totals']==b['totals'] and a['fund_ledger']==b['fund_ledger']


def test_invalid_shares_and_resealed_forged_matching_are_rejected():
    r=v4.promote(declared());r['financing']['matching']=[matching(r,shares={'national':.6,'local':.5})]
    with pytest.raises(ValueError,match='합계가1'):v4.assess(r)
    r['financing']['matching']=[matching(r)];out=v4.assess(r)
    out['matching_ledger'][0]['payments']['national']+=10
    unsigned=deepcopy(out);unsigned.pop('seal');out['seal']=fingerprint(unsigned)
    with pytest.raises(ValueError,match='재계산'):v4.validate(out)


def adaptive_request():
    ps=[policy(2,id='durable',pool='durable',stock=1,capex_krw=[50,50],opex_krw=[50,50],life_months=2,effects_annual_kg={'one':{'NOx':240.}}),
        policy(2,id='fast',pool='fast',stock=2,capex_krw=[100,100],opex_krw=[0,0],life_months=1,effects_annual_kg={'one':{'NOx':180.}})]
    old=v3.promote(request(2,policies=ps,budget_krw=[100,100],discount_rate=0))
    old['funds']=[fund('national',[100,100]),fund('local',[0,0])]
    old['rules']=[dict(fund='national',at_month=0,from_month=1,indicator='uptake',operator='lt',threshold=50.,budget_multiplier=0.)]
    old['observations']=[dict(month=0,indicator='uptake',value=40.,basis='scenario',source='합성 미래 예산 삭감 가정')]
    r=v4.promote(old)
    r['financing']['matching']=[dict(matching(r,components=['capex','variable_opex','fixed_opex'],shares={'national':1.}),policies=['durable','fast'])]
    return r


def test_future_funding_cut_cannot_reselect_committed_policy_or_past_cost_payments():
    r=adaptive_request();cut=v4.assess(r);v4.validate(cut)
    r['observations'][0]['value']=80.;uncut=v4.assess(r)
    assert uncut['orders']['durable'][0]==cut['orders']['durable'][0]==1
    assert uncut['orders']['fast'][0]==cut['orders']['fast'][0]==0
    assert cut['unpaid_expense_krw']==pytest.approx(50)
    assert cut['status']=='diagnostic_no_feasible_plan'
    assert [x for x in cut['allocation_ledger'] if x['month']==0]==[x for x in uncut['allocation_ledger'] if x['month']==0]
    assert cut['solver']['stages'][-1]['fixed_allocations']


def test_confirmed_past_requires_explicit_component_allocation_records():
    r=adaptive_request();r['rules']=[];r['observations']=[]
    baseline=v4.assess(r)
    r['frozen_months']=1
    for p in r['policies']:p['orders'][0]=baseline['orders'][p['id']][0]
    for fund_ in r['funds']:
        fund_['fixed_payments_krw'][0]=next(x['payment_krw'] for x in baseline['fund_ledger'] if x['fund']==fund_['id'] and x['month_index']==0)
    with pytest.raises(ValueError,match='비용·정책별 지급'):v4.assess(r)
    r['financing']['fixed_allocations']=[deepcopy(x) for x in baseline['allocation_ledger'] if x['month']==0]
    replay=v4.assess(r)
    assert replay['allocation_ledger']==baseline['allocation_ledger']


def test_service_report_and_saved_history_preserve_explicit_financing(tmp_path):
    from clicomap.assistant.conversation import new_state
    from clicomap.assistant.pathway_conversation import calculate
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from clicomap.reporting.policy_pathways import exports
    r=v4.promote(declared());r['financing']['matching']=[matching(r)]
    r['financing']['minimum_spend']=[dict(fund=None,from_month=0,through_month=1,minimum_krw=200,basis='합성 지급 하한')]
    state=calculate(new_state(),r);out=state['result']
    assert validate_result(out)==out
    assert out['document']['schema']==4 and out['document']['orders']['facility']==[0,2]
    assert out['tables']['의무 매칭 검토'][0]['판정']=='적용 지출 없음'
    assert out['tables']['의무 매칭 검토'][1]['판정']=='입력 비율 충족'
    assert out['tables']['최소 집행 검토'][0]['모형상지급_원']==pytest.approx(200)
    report=exports(out)
    assert '발주 월 지급' in report['html'] and '실제 회계 관측 아님' in report['html']
    store=HistoryStore(tmp_path/'history.sqlite3');owner,tid=new_id(),new_id()
    store.save(owner,tid,state,{},state['messages'])
    restored=store.load(owner,tid)['state']['result']
    assert restored==out and validate_result(restored)==out
    altered=deepcopy(out);altered['tables']['최소 집행 검토'][0]['부족액_원']=1
    unsigned=deepcopy(altered);unsigned.pop('seal');altered['seal']=fingerprint(unsigned)
    with pytest.raises(ValueError):validate_result(altered)


def test_funding_counterfactual_preserves_all_source_and_cost_constraints():
    from clicomap.planning.pathway_comparison import requests
    r=v4.promote(declared());r['funds'][0]['expiry_months']=[0]
    r['financing']['matching']=[matching(r)]
    r['financing']['minimum_spend']=[dict(fund='local',from_month=0,through_month=1,minimum_krw=100,basis='합성 의무')]
    before=deepcopy(r);variant=requests(r,['front_budget'])[0]
    assert r==before and variant['request']['financing']==r['financing']
    assert variant['request']['funds'][0]['expiry_months']==[0]
    assert [sum(f['grants_krw']) for f in variant['request']['funds']]==[100,100]
    assert variant['request']['budget_krw']==[200,0]
    assert v4.assess(r)['status']=='diagnostic_no_feasible_plan'
    assert v4.assess(variant['request'])['status']=='conditional_plan'


def test_global_carry_edit_changes_real_accounts_without_dropping_matching():
    from clicomap.assistant.pathway_edits import edit_request
    r=v4.promote(declared());r['funds'][0]['expiry_months']=[0]
    r['financing']['matching']=[matching(r)]
    edited,_=edit_request(r,'남는 예산은 전체 기간 이월해줘')
    assert all(not f['expiry_months'] for f in edited['funds'])
    assert edited['financing']==r['financing'] and r['funds'][0]['expiry_months']==[0]


def test_integer_optimization_matches_independent_exhaustive_cash_matching_oracle():
    """Enumerate physical schedules and shared cash by hand, without engine matrices."""
    from itertools import product
    # Two monthly purchase decisions, integer units, two distinct services.
    # A operates immediately; B is available one month after its order.
    a=policy(2,id='a',pool='a',stock=2,capacity=[2,2],capex_krw=[40,40],opex_krw=[0,0],
             life_months=2,effects_annual_kg={'one':{'NOx':120.},'low':{'NOx':60.}})
    b=policy(2,id='b',pool='b',stock=2,capacity=[2,2],capex_krw=[60,60],opex_krw=[0,0],
             lead_months=1,life_months=2,effects_annual_kg={'one':{'NOx':360.},'low':{'NOx':180.}})
    base=v3.promote(request(2,policies=[a,b],budget_krw=[100,100],discount_rate=0))
    base['funds']=[fund('national',[100,0]),fund('local',[0,100])]
    for timing,minimum in product(('monthly','window_total'),(0,80,200)):
        r=v4.promote(base)
        r['financing']['matching']=[dict(matching(r,timing=timing),policies=['a','b'],scope='aggregate')]
        if minimum:r['financing']['minimum_spend']=[dict(fund=None,from_month=0,through_month=1,minimum_krw=minimum,basis='합성 하한')]
        candidates=[]
        for a0,a1,b0,b1 in product(range(3),repeat=4):
            if a0+a1>2 or b0+b1>2:continue
            first=40*a0+60*b0;second=40*a1+60*b1;spend=first+second
            # Monthly 50/50 cannot spend before the local grant in month1.
            if timing=='monthly' and first:continue
            # A total-window split allows the first source to pay early, but
            # each source must finish at half the total required project cost.
            if spend>200 or (timing=='window_total' and first>spend/2):continue
            shortfall=max(0,minimum-spend)
            worst_effect=10*a0+5*a1+15*b0
            candidates.append((shortfall,-worst_effect,spend))
        expected=min(candidates);out=v4.assess(r)
        actual_shortfall=sum(x['shortfall_krw'] for x in out['minimum_spend_ledger'])
        assert (actual_shortfall,-out['totals']['NOx']['low_kg'],out['nominal_spend_krw'])==pytest.approx(expected,abs=.01)
        assert out['unpaid_expense_krw']==pytest.approx(0,abs=.01)


@pytest.mark.parametrize('diagnostic',[False,True])
def test_workspace_keeps_financing_diagnostics_and_validated_exports_visible(monkeypatch,tmp_path,diagnostic):
    from streamlit.testing.v1 import AppTest
    from clicomap.assistant.conversation import new_state
    from clicomap.assistant.pathway_conversation import calculate
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from portfolio_support import resources
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=new_id(),persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:HistoryStore(tmp_path/'history.sqlite3'))
    r=v4.promote(declared(price=60 if diagnostic else 100))
    r['financing']['matching']=[matching(r)]
    r['financing']['minimum_spend']=[dict(fund=None,from_month=0,through_month=1,minimum_krw=200,basis='합성 하한')]
    state=calculate(new_state(),r)
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=30)
    app.session_state['cw_state']=state
    app.session_state['cw_view']='결과'
    app.run()
    assert not app.exception and app.get('plotly_chart')
    if diagnostic:assert any('원래 조건을 충족한 추천안이 아닙니다' in c.value for c in app.caption)
    else:assert app.session_state['cw_state']['result']['document']['status']=='conditional_plan'

    app.button(key='cw_result_details').click().run()
    assert not app.exception and app.radio(key='cw_result_detail_tab').value=='결과 표'
    details=next(node for node in app.main if node.key=='cw_result_detail_content')
    assert details.tabs[0].label=='매칭·집행'
    assert {'비용별 매칭','최소 집행','재원 계정','운영비 구성'}<={t.label for t in details.tabs}

    app.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert not app.exception and len(app.get('download_button'))==3 and len(app.chat_input)==1
