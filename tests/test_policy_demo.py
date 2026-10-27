from copy import deepcopy
import json
import pandas as pd
import pytest
from clicomap.planning.policy_demo import assess,validate
from clicomap.planning.documents import fingerprint
from clicomap.reporting.policy_demo import html_report,csv_report
from clicomap.assistant.demo import suggest


def stock():
    return pd.DataFrame([dict(sgg_code='11680',year=2023,sector=s,nox_tpy=v) for s,v in
        [('도로이동오염원',365.),('에너지산업 연소',100.),('제조업 연소',200.),('생산공정',65.)]])


def request(group='short'):
    policies=['vehicle_restriction','industrial_operation'] if group=='short' else ['ev_transition','industrial_control']
    return dict(question='강남구 정책 비교',group=group,region='11680',region_name='서울 강남구',base_year=2023,
        start='2024-01-01',days=2,years=2,budget_million=50.,minimum_tonnes=None,discount_pct=10.,price_year=2026,
        objective='max_reduction',source_note='합성 조건, 실제 정책 검증 아님',confirmed=True,
        candidates=[dict(id=str(i),name=k,policy=k,reduction_pct=10.*(i+1),active_days=2,
            investment=10.,operating=5.,savings=0.,source='합성 가정') for i,k in enumerate(policies)])


def test_leap_days_existing_sector_goal_budget_and_replay():
    q=request();d=assess(stock(),q,{'test':'synthetic'})
    assert d['candidates'][0]['reduction_tonnes']==pytest.approx(365*.1*2/366)
    assert d['candidates'][1]['reduction_tonnes']==pytest.approx(365*.2*2/366)
    assert d['best_ids']==['1'] and d['candidates'][0]['gross_cost_million']==20
    assert validate(json.loads(json.dumps(d,sort_keys=True)))==d
    assert html_report(d)==html_report(json.loads(json.dumps(d,sort_keys=True)))


def test_long_finance_discount_and_gross_budget_not_net_savings():
    q=request('long');q['objective']='min_cost';q['budget_million']=15
    for row in q['candidates']:row['savings']=100
    d=assess(stock(),q)
    assert d['best_ids']==[]
    assert d['candidates'][0]['gross_cost_million']==20
    assert d['candidates'][0]['net_present_cost_million']==pytest.approx(10-95/1.1-95/1.1**2)
    q['budget_million']=20;d=assess(stock(),q)
    assert d['best_ids']==['0','1']
    assert d['candidates'][0]['reduction_tonnes']==pytest.approx(73)


def test_missing_savings_not_zero_budget_still_known():
    q=request();q['objective']='min_cost';q['candidates'][0]['savings']=None
    d=assess(stock(),q)
    assert d['candidates'][0]['gross_cost_million']==20
    assert d['candidates'][0]['net_present_cost_million'] is None
    assert d['candidates'][0]['status']=='unknown' and d['best_ids']==['1']


def test_missing_inventory_and_zero_goal_unit_cost():
    q=request();s=stock();s.loc[s.sector.eq('생산공정'),'nox_tpy']=None
    assert assess(s,q)['candidates'][1]['reduction_tonnes'] is None
    q['objective']='min_unit_cost'
    for row in q['candidates']:row['reduction_pct']=0
    assert assess(stock(),q)['best_ids']==[]


@pytest.mark.parametrize('mutation',[lambda q:q.update(confirmed=False),
    lambda q:q['candidates'][0].update(policy='indoor_filtration'),lambda q:q['candidates'][0].update(reduction_pct=float('nan')),
    lambda q:q['candidates'][0].update(active_days=3),lambda q:q['candidates'][1].update(id='0'),
    lambda q:q.update(budget_million=True)])
def test_invalid_scope_or_values(mutation):
    q=request();mutation(q)
    with pytest.raises(ValueError):assess(stock(),q)


def test_resealed_tampering_rejected_and_exports_escape():
    q=request();q['candidates'][0]['name']='<script>alert(1)</script>';q['candidates'][1]['name']='=SUM(1,2)'
    d=assess(stock(),q)
    assert '<script>' not in html_report(d) and '&lt;script&gt;' in html_report(d)
    assert '""text""' in csv_report(d).decode('utf-8-sig')
    broken=deepcopy(d);broken['best_ids']=['0'];broken['seal']=fingerprint({k:v for k,v in broken.items() if k!='seal'})
    with pytest.raises(ValueError):validate(broken)


def test_question_fields_and_no_fabricated_costs():
    r=suggest('서울 강남구에서 예산5천만원 이틀 차량 운행제한 최대 감축',[dict(code='11680',name='서울 강남구')])
    assert r['fields']['budget_million']==50 and r['fields']['days']==2 and r['fields']['group']=='short'
    assert not {'investment','savings','reduction_pct'} & set(r['fields'])
    assert 'group' not in suggest('도시숲이 건강에 얼마나 좋아?',[])['fields']
