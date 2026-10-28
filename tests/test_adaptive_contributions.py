"""Exact native policy contributions remain separate from whole-plan effects."""
from copy import deepcopy
import json
import pytest

from clicomap.data_access.policy_portfolio import load_portfolio
from clicomap.planning.fixed_policy import assess
from clicomap.reporting.adaptive_results import build
from clicomap.reporting.adaptive_report import render
from clicomap.scenarios.emission_inventory import SPECIES
from municipal_support import context
from portfolio_support import request


def review(bus=3,boiler=60,budget=50_000_000):
    r=request(mode='fixed_effect',budget_krw=budget,bus_capacity=None,boiler_capacity=None,
        question='버스3대와 보일러60대 설치 시 각각의 효과를 알려줘')|dict(bus_quantity=bus,boiler_quantity=boiler)
    doc=assess(load_portfolio(),r)
    result=dict(kind='portfolio',document=doc,summary='지정 실행량의 조건부 효과',inputs=[],
        adapter_request=dict(fields={'view_purpose':'effects'},question=r['question']))
    return dict(result=result,observations=context())


def test_native_contribution_ledger_has_exact_quantities_all_species_and_no_reranking():
    record=review();before=deepcopy(record);vm=build(record);doc=record['result']['document']
    assert vm['policy_contributions']==doc['policy_contributions']
    assert [p['quantity'] for p in vm['policy_contributions']]==[3,60]
    assert len(vm['contribution_effects'])==2*len(SPECIES)
    assert vm['focus_id']=='fixed_requested' and doc['best_ids']==[]
    assert vm['allocation_rows'][0]['quantities']==[3,60] and vm['allocation_rows'][0]['status']=='fail'
    for native in doc['policy_contributions']:
        rows=[r for r in vm['contribution_effects'] if r['policy']==native['policy']]
        assert [row['pollutant'] for row in rows]==list(SPECIES)
        for row in rows:
            s=row['pollutant']
            assert row['minimum_tonnes']==native['minimum_reductions'][s]
            assert row['maximum_tonnes']==native['maximum_reductions'][s]
            assert row['scenario_effects_kg']=={case:values[s] for case,values in native['scenario_effects_kg'].items()}
            assert not row['physical_effect_validated']
    assert record==before and build(json.loads(json.dumps(record)))==vm
    vm['policy_contributions'][0]['quantity']=999
    assert record==before


def test_unknown_vehicle_co_and_negative_boiler_pm_stay_separate_from_combined_effect():
    vm=build(review())
    rows={(r['policy'],r['pollutant']):r for r in vm['contribution_effects']}
    assert rows['bus_pm_nox','CO']['status']=='unknown'
    assert rows['bus_pm_nox','CO']['minimum_tonnes'] is None
    assert all(v is None for v in rows['bus_pm_nox','CO']['scenario_effects_kg'].values())
    assert rows['lng_boiler','CO']['status']=='reduction'
    assert rows['lng_boiler','CO']['minimum_tonnes']*1000==pytest.approx(212.05100105374078)
    assert rows['lng_boiler','PM2.5']['status']=='increase'
    assert rows['lng_boiler','PM2.5']['minimum_tonnes']<0
    combined=next(r for r in vm['effects'] if r['plan_id']=='fixed_requested' and r['pollutant']=='CO')
    assert combined['status']=='partial' and combined['minimum_tonnes'] is None
    assert all('public_cost_krw' not in r for r in vm['contribution_effects'])


def test_html_exposes_each_exact_quantity_and_all_species_with_safe_complete_ledger():
    record=review();native=record['result']['document']['policy_contributions']
    native[0]['name']='<script>untrusted-policy</script>'
    html=render(record);start=html.index('<div data-ledger="policy-contributions">')
    ledger=html[start:html.index('</section>',start)]
    assert '직접 배출 산술 귀속 원장' in ledger and '전체 계획에 이미 포함된 값' in ledger
    assert '지정 3대' in ledger and '지정 60대' in ledger
    assert '자료 미연결 · 효과 미평가' in ledger and '조건부 증가' in ledger
    assert all('<td>'+s+'</td>' in ledger for s in SPECIES)
    assert '<script>untrusted-policy</script>' not in html and '&lt;script&gt;untrusted-policy&lt;/script&gt;' in ledger
    assert '정책별 지정량·경우별 효과 원본 원장' in ledger
    assert render(json.loads(json.dumps(record)))==html


def test_inactive_policy_has_no_fabricated_contribution_and_older_record_is_supported():
    record=review(bus=0);vm=build(record)
    assert len(vm['policy_contributions'])==1 and len(vm['contribution_effects'])==9
    assert vm['policy_contributions'][0]['policy']=='lng_boiler'
    record['result']['document'].pop('policy_contributions')
    old=build(record)
    assert old['policy_contributions']==old['contribution_effects']==[]
    assert 'data-ledger="policy-contributions"' not in render(record)


def test_optimized_record_cannot_inherit_fixed_contributions():
    record=review();record['result']['document']['kind']='municipal_policy_portfolio'
    record['result']['document']['model']='municipal_policy_portfolio_v1'
    record['result']['document']['request']['mode']='max_reduction'
    record['result']['document']['best_ids']=['fixed_requested']
    vm=build(record)
    assert not vm['fixed'] and vm['policy_contributions']==vm['contribution_effects']==[]
